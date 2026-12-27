"""人机自对弈的卡牌统计，用于平衡性参考（无渲染、无网络）。

用法：
    python tools/balance_report.py --games 400
    python tools/balance_report.py --games 400 --workers 8 --json-out balance.json

统计口径：
- deck_win_rate：某张牌分到某方初始牌堆时，该方胜率。非 DEBUG 下每局每张牌
  只会分到一方牌堆，因此样本量等于对局数，比“打出时胜率”受操作选择偏差影响小。
- play_win_rate：这张牌被使用时，使用方胜率，仅作辅助参考。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _run_games(args: argparse.Namespace) -> list[dict[str, Any]]:
    from server.bot_trainer import play_headless_match
    from server.bot import load_bot_params

    params = load_bot_params(args.params)

    async def runner() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for seed in range(args.seed, args.seed + args.games):
            result = await play_headless_match(
                params, params,
                seed=seed,
                max_turns=args.max_turns,
                track_cards=True,
            )
            results.append(result)
        return results

    return asyncio.run(runner())


def _game_chunk(payload: tuple[Path | None, int, int, int]) -> list[dict[str, Any]]:
    params_path, seed, count, max_turns = payload
    args = argparse.Namespace(
        params=params_path, seed=seed, games=count, max_turns=max_turns
    )
    return _run_games(args)


def main() -> int:
    parser = argparse.ArgumentParser(description="WarOfChronos 平衡性统计")
    parser.add_argument("--games", type=int, default=400)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-turns", type=int, default=150)
    parser.add_argument("--params", type=Path, default=None,
                        help="人机参数文件，默认 server/bot_params.json")
    parser.add_argument("--workers", type=int, default=1,
                        help="并行进程数；默认单进程，便于后台观察进度")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--debug", action="store_true",
                        help="使用 DEBUG 规则（彩蛋牌、12 行动点槽）")
    parser.add_argument("--min-appearances", type=int, default=0)
    args = parser.parse_args()

    os.environ["WOC_DEBUG"] = "1" if args.debug else "0"
    from game.Cards import allCards

    results: list[dict[str, Any]]
    if args.workers > 1:
        chunk_size = max(1, args.games // args.workers)
        chunks: list[tuple[Path | None, int, int, int]] = []
        remaining = args.games
        seed = args.seed
        while remaining > 0:
            count = min(chunk_size, remaining)
            chunks.append((args.params, seed, count, args.max_turns))
            seed += count
            remaining -= count
        with ProcessPoolExecutor(max_workers=args.workers) as executor:
            results = [
                game
                for chunk in executor.map(_game_chunk, chunks)
                for game in chunk
            ]
    else:
        results = _run_games(args)

    side_wins = {"A": 0, "B": 0, "draw": 0}
    errors = 0
    turns: list[int] = []
    deck_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"appear": 0, "win": 0, "draw": 0, "loss": 0}
    )
    play_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"plays": 0, "win": 0, "draw": 0, "loss": 0}
    )

    for game in results:
        if "error" in game:
            errors += 1
            continue
        winner = game["winner"]
        side_wins[winner] = side_wins.get(winner, 0) + 1
        turns.append(game["turns"])
        for side in ("A", "B"):
            if winner == side:
                outcome = "win"
            elif winner == "draw":
                outcome = "draw"
            else:
                outcome = "loss"
            for cid, count in game["initial_decks"][side].items():
                entry = deck_stats[str(cid)]
                entry["appear"] += count
                entry[outcome] += count
            for cid, count in game["played"][side].items():
                entry = play_stats[str(cid)]
                entry["plays"] += count
                entry[outcome] += count

    def win_rate(entry: dict[str, int], total_key: str) -> float:
        total = entry[total_key]
        if total <= 0:
            return 0.0
        return (entry["win"] + 0.5 * entry["draw"]) / total

    rows: list[dict[str, Any]] = []
    for cid, entry in deck_stats.items():
        if entry["appear"] < args.min_appearances:
            continue
        cid_int = int(cid)
        card = allCards[cid_int]
        played = play_stats.get(cid, {"plays": 0, "win": 0, "draw": 0, "loss": 0})
        rows.append({
            "id": cid_int,
            "name": card.name,
            "cost": card.cost,
            "appear": entry["appear"],
            "deck_win_rate": win_rate(entry, "appear"),
            "plays": played["plays"],
            "play_win_rate": win_rate(played, "plays"),
        })

    print(
        f"games={sum(side_wins.values())} A={side_wins.get('A', 0)} "
        f"B={side_wins.get('B', 0)} draw={side_wins.get('draw', 0)} "
        f"errors={errors} avg_turns={sum(turns)/max(1, len(turns)):.1f}"
    )
    rows.sort(key=lambda row: (-row["deck_win_rate"], row["id"]))
    print("\n牌堆胜率最高 20 张（牌堆胜率 / 出现次数 / 打出次数 / 打出胜率）:")
    for row in rows[:20]:
        print(
            f"  {row['deck_win_rate']:6.3f}  {row['appear']:4d}  {row['plays']:4d}  "
            f"{row['play_win_rate']:6.3f}  [{row['id']:02d}] {row['name']}"
        )
    print("\n牌堆胜率最低 20 张:")
    for row in rows[-20:]:
        print(
            f"  {row['deck_win_rate']:6.3f}  {row['appear']:4d}  {row['plays']:4d}  "
            f"{row['play_win_rate']:6.3f}  [{row['id']:02d}] {row['name']}"
        )

    if args.json_out is not None:
        payload: dict[str, Any] = {
            "args": {**vars(args), "params": str(args.params) if args.params else None,
                     "json_out": str(args.json_out)},
            "side_wins": side_wins,
            "errors": errors,
            "rows": rows,
        }
        args.json_out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\n已写入 {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

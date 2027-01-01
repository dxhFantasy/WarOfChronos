"""Headless (μ+λ) evolution strategy for the heuristic bot.

Each generation reloads the latest saved champion from the local parameter file
and uses it as the opponent for the whole generation. The μ parents generate λ
offspring by mutation; all μ+λ individuals are evaluated against that
opponent, and the best μ are selected as the next generation's parents
(truncation selection). The best of μ+λ is written back immediately and becomes
the next generation's opponent.

All μ+λ individuals in a generation are submitted to the parallel evaluator at
once. Games are CPU-bound pure Python, so a process pool is used instead of
threads: Python threads would be serialized by the GIL, and the game engine
also uses process-local global random state. Use ``--workers 1`` for
debugging/serial runs.
"""
from __future__ import annotations

import asyncio
import os
import random
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .bot import (
    BotParams,
    PARAM_BOUNDS,
    SimpleBot,
    load_bot_params,
    params_from_mapping,
    save_bot_params,
)
from .game_session import GameSession

MARGIN_WEIGHT = 0.1


class _SinkConnection:
    """Connection stub that records protocol errors and discards everything else."""

    def __init__(self) -> None:
        self.errors: list[str] = []

    async def send(self, data: dict[str, Any]) -> None:
        if data.get("type") == "error":
            self.errors.append(str(data.get("message")))


async def _sink_broadcast(_data: dict[str, Any]) -> None:
    return None


def _params(genome: Mapping[str, Any] | BotParams) -> BotParams:
    if isinstance(genome, BotParams):
        return genome
    return params_from_mapping(dict(genome))


async def play_headless_match(
    params_a: Mapping[str, Any] | BotParams,
    params_b: Mapping[str, Any] | BotParams,
    seed: int,
    max_turns: int = 150,
    track_cards: bool = False,
) -> dict[str, Any]:
    """Play one complete headless game and return a compact result dict."""
    # Make the card pool split, deck shuffles and interpreter RNG reproducible.
    import game.Cards as cards_module

    random.seed(seed)
    cards_module.Shuffle()

    conn_a = _SinkConnection()
    conn_b = _SinkConnection()
    session = GameSession(conn_a, conn_b, _sink_broadcast, headless=True)
    session.game.effectInterp.rng.seed(seed ^ 0x5F3759DF)
    await session.start_game()

    bots: dict[str, SimpleBot] = {
        "A": SimpleBot(session, "A", _params(params_a)),
        "B": SimpleBot(session, "B", _params(params_b)),
    }
    played: dict[str, dict[int, int]] = {"A": {}, "B": {}}
    initial_decks: dict[str, dict[int, int]] = {"A": {}, "B": {}}
    if track_cards:
        for side_name in ("A", "B"):
            player = session.game.GetPlayer(side_name)
            if player is None:
                continue
            counts: dict[int, int] = {}
            for handcard in player.handCards:
                counts[handcard.id] = counts.get(handcard.id, 0) + 1
            for card_id in player.deck:
                counts[card_id] = counts.get(card_id, 0) + 1
            initial_decks[side_name] = counts
    turns = 0
    error: str | None = None

    while session.status.name == "PLAYING" and turns < max_turns:
        side: str = "A" if session.game.IsTurn("A") else "B"
        bot = bots[side]  # type: ignore[assignment]
        for _ in range(SimpleBot.MAX_ACTIONS_PER_TURN):
            if session.status.name != "PLAYING":
                break
            action = bot.choose_action()
            if action is None:
                break
            card_id: int | None = None
            if track_cards and action.get("op_type") in ("use_card", "deploy_unit"):
                player = session.game.GetPlayer(side)
                index = action.get("card_index")
                if player is not None and isinstance(index, int) \
                        and 0 <= index < len(player.handCards):
                    card_id = player.handCards[index].id
            await session.handle_action(side, action)
            if conn_a.errors or conn_b.errors:
                error = "; ".join(conn_a.errors + conn_b.errors)
                break
            if track_cards and card_id is not None:
                played[side][card_id] = played[side].get(card_id, 0) + 1
        if error is not None:
            break
        if session.status.name != "PLAYING":
            break
        await session.handle_action(side, {"op_type": "end_turn"})
        if conn_a.errors or conn_b.errors:
            error = "; ".join(conn_a.errors + conn_b.errors)
            break
        turns += 1

    winner = session.game.GetWinner()
    if winner is None:
        if session.status.name == "PLAYING" and turns >= max_turns:
            hq_a = session.game.playerA.hq
            hq_b = session.game.playerB.hq
            if hq_a > hq_b:
                winner = "A"
            elif hq_b > hq_a:
                winner = "B"
            else:
                winner = "draw"
        else:
            winner = "draw"

    result: dict[str, Any] = {
        "winner": winner,
        "turns": turns,
        "hq_a": session.game.playerA.hq,
        "hq_b": session.game.playerB.hq,
        "status": session.status.name,
    }
    if error is not None:
        result["error"] = error
    if track_cards:
        result["played"] = played
        result["initial_decks"] = initial_decks
    return result


async def evaluate_params(
    params: Mapping[str, Any] | BotParams,
    opponent: Mapping[str, Any] | BotParams,
    seeds: list[int],
    max_turns: int = 150,
) -> dict[str, Any]:
    """Evaluate one parameter set against the opponent with mirrored sides."""
    wins = draws = losses = 0
    margins: list[float] = []
    errors: list[str] = []
    games = 0
    for index, seed in enumerate(seeds):
        if index % 2 == 0:
            result = await play_headless_match(params, opponent, seed, max_turns)
            my_side = "A"
        else:
            result = await play_headless_match(opponent, params, seed, max_turns)
            my_side = "B"
        if "error" in result:
            errors.append(str(result["error"]))
            continue
        games += 1
        winner = result["winner"]
        if winner == my_side:
            wins += 1
        elif winner == "draw":
            draws += 1
        else:
            losses += 1
        my_hq = result["hq_a"] if my_side == "A" else result["hq_b"]
        opp_hq = result["hq_b"] if my_side == "A" else result["hq_a"]
        margin = max(-2.0, min(2.0, (my_hq - opp_hq) / 30.0))
        margins.append(margin)

    if games == 0:
        return {
            "fitness": -1e9,
            "win_rate": 0.0,
            "draw_rate": 0.0,
            "games": 0,
            "avg_margin": 0.0,
            "errors": errors,
        }
    win_rate = (wins + 0.5 * draws) / games
    avg_margin = sum(margins) / len(margins)
    return {
        "fitness": win_rate + MARGIN_WEIGHT * avg_margin,
        "win_rate": win_rate,
        "draw_rate": draws / games,
        "games": games,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "avg_margin": avg_margin,
        "errors": errors,
    }


def _evaluate_task(
    payload: tuple[Mapping[str, Any], Mapping[str, Any], list[int], int]
) -> dict[str, Any]:
    params, opponent, seeds, max_turns = payload
    try:
        return asyncio.run(evaluate_params(params, opponent, seeds, max_turns))
    except Exception as err:  # keep a bad genome from killing the pool
        return {
            "fitness": -1e9,
            "win_rate": 0.0,
            "draw_rate": 0.0,
            "games": 0,
            "avg_margin": 0.0,
            "errors": [repr(err)],
        }


def _genome(params: BotParams | Mapping[str, Any]) -> dict[str, float]:
    if isinstance(params, BotParams):
        return {key: float(value) for key, value in asdict(params).items()}
    return {key: float(params[key]) for key in PARAM_BOUNDS}


def _clamp_genome(genome: dict[str, float]) -> dict[str, float]:
    return {
        key: max(PARAM_BOUNDS[key][0], min(PARAM_BOUNDS[key][1], float(genome[key])))
        for key in PARAM_BOUNDS
    }


def _random_genome(rng: random.Random, base: dict[str, float],
                   scale: float = 0.15) -> dict[str, float]:
    genome: dict[str, float] = {}
    for key, (lo, hi) in PARAM_BOUNDS.items():
        if rng.random() < 0.08:
            genome[key] = rng.uniform(lo, hi)
        else:
            genome[key] = base[key] + rng.gauss(0.0, scale * (hi - lo))
    return _clamp_genome(genome)


def _mutate(genome: dict[str, float], rng: random.Random,
            rate: float, scale: float) -> dict[str, float]:
    for key, (lo, hi) in PARAM_BOUNDS.items():
        roll = rng.random()
        if roll < rate:
            genome[key] += rng.gauss(0.0, scale * (hi - lo))
        if roll < rate * 0.1:
            genome[key] = rng.uniform(lo, hi)
    return _clamp_genome(genome)


def run_evolution(
    *,
    generations: int = 15,
    population_size: int = 24,
    offspring_size: int | None = None,
    games_per_individual: int = 12,
    workers: int | None = None,
    seed: int = 1,
    max_turns: int = 150,
    out_path: str | os.PathLike[str] | None = None,
    baseline_path: str | os.PathLike[str] | None = None,
    init_path: str | os.PathLike[str] | None = None,
    mutation_rate: float = 0.25,
    mutation_scale: float = 0.08,
    verbose: bool = True,
) -> dict[str, Any]:
    mu = int(population_size)
    lam = int(offspring_size) if offspring_size is not None else mu
    if generations < 1 or mu < 1 or lam < 1 or games_per_individual < 1:
        raise ValueError("generations/population/offspring/games 参数不合法")
    if workers is None:
        workers = mu + lam
    workers = max(1, int(workers))

    if out_path is None:
        out_path = Path(__file__).resolve().with_name("bot_params.json")
    out_path = Path(out_path)
    if baseline_path is not None:
        baseline = load_bot_params(baseline_path)
    else:
        # 继续进化：把上次保存的本地参数当作当前基线；不存在时使用内置默认值。
        baseline = load_bot_params(out_path)
    baseline_genome: dict[str, float] = _genome(baseline)

    if init_path is not None:
        seed_genome = _genome(load_bot_params(init_path))
    else:
        seed_genome = dict(baseline_genome)

    rng = random.Random(seed)
    seed_rng = random.Random(seed ^ 0x9E3779B9)

    parents: list[dict[str, float]] = [dict(seed_genome)]
    if baseline_genome != seed_genome and mu > 1:
        parents.append(dict(baseline_genome))
    while len(parents) < mu:
        parents.append(_random_genome(rng, baseline_genome))
    parents = parents[:mu]

    champion_genome: dict[str, float] = dict(baseline_genome)
    champion_result: dict[str, Any] | None = None
    champion_generation = 0
    out_written = False
    completed = False
    started = time.perf_counter()

    def save_champion(generation: int, validated: bool = False) -> None:
        nonlocal out_written
        if champion_result is None:
            return
        meta = {
            "generation": generation,
            "fitness": champion_result.get("fitness"),
            "win_rate": champion_result.get("win_rate"),
            "draw_rate": champion_result.get("draw_rate"),
            "avg_margin": champion_result.get("avg_margin"),
            "games_evaluated": champion_result.get("games"),
            "validated": validated or bool(champion_result.get("validation", False)),
            "games_per_individual": games_per_individual,
            "max_turns": max_turns,
            "strategy": "(mu+lambda)-ES",
            "population": mu,
            "offspring": lam,
            "seed": seed,
            "workers": workers,
            "fitness_formula": "win_rate + 0.1 * avg_margin",
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        save_bot_params(champion_genome, out_path, meta)
        out_written = True

    executor: ProcessPoolExecutor | None = None
    if workers > 1:
        executor = ProcessPoolExecutor(max_workers=workers)
    try:
        for generation in range(1, generations + 1):
            # 第二代起，每代都重新读取上一代写出的冠军作为本代对手。
            if generation > 1:
                if out_path.is_file():
                    baseline_genome = _genome(load_bot_params(out_path))
                else:
                    baseline_genome = dict(champion_genome)
                if baseline_genome not in parents:
                    parents.insert(0, dict(baseline_genome))
                    parents = parents[:mu]

            gen_started = time.perf_counter()
            # μ 个父代通过随机复制 + 高斯变异产生 λ 个子代；(μ+λ)-ES 不做交叉。
            offspring: list[dict[str, float]] = []
            for _ in range(lam):
                parent = parents[rng.randrange(mu)]
                offspring.append(_mutate(dict(parent), rng, mutation_rate, mutation_scale))
            candidates = parents + offspring
            seeds = [seed_rng.randrange(0, 2**31) for _ in range(games_per_individual)]
            tasks = [
                (genome, baseline_genome, seeds, max_turns)
                for genome in candidates
            ]
            results: list[dict[str, Any]]
            if executor is not None:
                results = list(executor.map(_evaluate_task, tasks))
            else:
                results = [_evaluate_task(task) for task in tasks]

            def rankKey(index: int) -> float:
                return float(results[index]["fitness"])

            ranking = sorted(
                range(len(candidates)),
                key=rankKey,
                reverse=True,
            )
            top = ranking[0]
            top_result = results[top]
            if top_result.get("games", 0) > 0:
                champion_genome = dict(candidates[top])
                champion_result = dict(top_result)
                champion_generation = generation
                save_champion(generation)

            mean_fitness = sum(r["fitness"] for r in results) / len(results)
            mean_win_rate = sum(r["win_rate"] for r in results) / len(results)
            errors = [e for r in results for e in r.get("errors", [])]
            if verbose:
                opponent = "上代冠军" if generation > 1 else "初始基线"
                print(
                    f"gen {generation:>3}/{generations} | μ={mu} λ={lam} | 对手={opponent} | "
                    f"best fit={results[top]['fitness']:.4f} "
                    f"win={results[top]['win_rate']:.3f} | "
                    f"mean fit={mean_fitness:.4f} mean win={mean_win_rate:.3f} | "
                    f"gen_time={time.perf_counter() - gen_started:.1f}s"
                    + (f" | errors={len(errors)}" if errors else ""),
                    flush=True,
                )

            # (μ+λ) 截断选择：从父代和子代共 μ+λ 个个体中保留最好的 μ 个
            parents = [dict(candidates[index]) for index in ranking[:mu]]
        completed = True

        # 最终用一组全新的验证对局，在最后一代基线和最后一代前列中确认结果。
        candidates = [dict(baseline_genome)]
        for genome in [dict(parents[index]) for index in range(min(4, len(parents)))]:
            if genome not in candidates:
                candidates.append(genome)
        validation_games = max(4, games_per_individual)
        validation_seeds = [seed_rng.randrange(0, 2**31) for _ in range(validation_games)]
        validation_tasks = [
            (genome, baseline_genome, validation_seeds, max_turns)
            for genome in candidates
        ]
        if executor is not None:
            validation_results = list(executor.map(_evaluate_task, validation_tasks))
        else:
            validation_results = [_evaluate_task(task) for task in validation_tasks]
        valid_indexes = [
            index for index, result in enumerate(validation_results)
            if result.get("games", 0) > 0
        ]
        if valid_indexes:
            winner = max(valid_indexes, key=lambda i: validation_results[i]["fitness"])
            champion_genome = candidates[winner]
            champion_result = dict(validation_results[winner])
            champion_result["validation"] = True
            champion_generation = generations
            save_champion(generations, validated=True)
            if verbose:
                print(
                    f"验证：{len(candidates)} 个候选 × {validation_games} 局 | "
                    f"最优 fit={champion_result.get('fitness'):.4f} "
                    f"win={champion_result.get('win_rate'):.3f}",
                    flush=True,
                )
    except KeyboardInterrupt:
        if verbose:
            print("训练被中断，正在保存当前最优参数…", flush=True)
    finally:
        if executor is not None:
            executor.shutdown(wait=True)

    if champion_result is None:
        champion_result = {"fitness": 0.0, "win_rate": 0.0}
    if out_written and verbose:
        print(
            f"已保存最优参数：{out_path} | 第 {champion_generation} 代 | "
            f"fit={champion_result.get('fitness')} win={champion_result.get('win_rate')} | "
            f"总耗时={time.perf_counter() - started:.1f}s",
            flush=True,
        )
    return {
        "best_genome": champion_genome,
        "best_result": champion_result,
        "best_generation": champion_generation,
        "out_path": str(out_path),
        "baseline": baseline_genome,
        "completed": completed,
    }

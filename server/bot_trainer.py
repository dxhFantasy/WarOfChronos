"""Headless self-play and evolutionary tuning for the heuristic bot.

The game is simulated entirely in memory: no WebSocket, no browser, no state
serialization. ``train_bot.py`` runs this in the background while the server
keeps using whatever parameters are currently saved locally.

CPU-bound games do not benefit from Python threads because of the GIL, so the
population is evaluated with a process pool (``ProcessPoolExecutor``).
Use ``--workers 1`` for debugging/serial runs.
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


def _crossover(a: dict[str, float], b: dict[str, float],
               rng: random.Random) -> dict[str, float]:
    child: dict[str, float] = {}
    for key in PARAM_BOUNDS:
        if rng.random() < 0.5:
            child[key] = a[key]
        else:
            alpha = rng.random()
            child[key] = a[key] + (b[key] - a[key]) * alpha
    return child


def _mutate(genome: dict[str, float], rng: random.Random,
            rate: float, scale: float) -> dict[str, float]:
    for key, (lo, hi) in PARAM_BOUNDS.items():
        roll = rng.random()
        if roll < rate:
            genome[key] += rng.gauss(0.0, scale * (hi - lo))
        if roll < rate * 0.1:
            genome[key] = rng.uniform(lo, hi)
    return _clamp_genome(genome)


def _tournament(population: list[dict[str, float]],
                results: list[dict[str, Any]],
                rng: random.Random, size: int = 3) -> dict[str, float]:
    count = min(size, len(population))
    indexes = rng.sample(range(len(population)), count)
    best = max(indexes, key=lambda i: results[i]["fitness"])
    return population[best]


def run_evolution(
    *,
    generations: int = 15,
    population_size: int = 24,
    games_per_individual: int = 12,
    workers: int | None = None,
    seed: int = 1,
    max_turns: int = 150,
    out_path: str | os.PathLike[str] | None = None,
    baseline_path: str | os.PathLike[str] | None = None,
    init_path: str | os.PathLike[str] | None = None,
    mutation_rate: float = 0.25,
    mutation_scale: float = 0.08,
    elite_size: int | None = None,
    verbose: bool = True,
) -> dict[str, Any]:
    if generations < 1 or population_size < 2 or games_per_individual < 1:
        raise ValueError("generations/population/games 参数不合法")
    if workers is None:
        workers = min(8, os.cpu_count() or 1)
    workers = max(1, int(workers))

    if out_path is None:
        out_path = Path(__file__).resolve().with_name("bot_params.json")
    out_path = Path(out_path)
    if baseline_path is not None:
        baseline = load_bot_params(baseline_path)
    else:
        # 继续进化：把上次保存的本地参数当作当前基线；不存在时使用内置默认值。
        baseline = load_bot_params(out_path)
    baseline_genome = _genome(baseline)

    if init_path is not None:
        seed_genome = _genome(load_bot_params(init_path))
    else:
        seed_genome = dict(baseline_genome)

    rng = random.Random(seed)
    seed_rng = random.Random(seed ^ 0x9E3779B9)
    if elite_size is None:
        elite_size = max(1, population_size // 12)
    elite_size = max(1, min(population_size - 1, elite_size))

    population: list[dict[str, float]] = [dict(seed_genome)]
    if baseline_genome != seed_genome:
        population.append(dict(baseline_genome))
    while len(population) < population_size:
        population.append(_random_genome(rng, baseline_genome))

    best_genome = dict(population[0])
    best_result: dict[str, Any] | None = None
    best_generation = 0
    out_written = False
    completed = False
    started = time.perf_counter()

    def save_best(generation: int) -> None:
        nonlocal out_written
        if best_result is None:
            return
        meta = {
            "generation": generation,
            "fitness": best_result.get("fitness"),
            "win_rate": best_result.get("win_rate"),
            "draw_rate": best_result.get("draw_rate"),
            "avg_margin": best_result.get("avg_margin"),
            "games_evaluated": best_result.get("games"),
            "validated": bool(best_result.get("validation", False)),
            "games_per_individual": games_per_individual,
            "max_turns": max_turns,
            "population": population_size,
            "seed": seed,
            "workers": workers,
            "fitness_formula": "win_rate + 0.1 * avg_margin",
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        save_bot_params(best_genome, out_path, meta)
        out_written = True

    executor: ProcessPoolExecutor | None = None
    ranking: list[int] = []
    if workers > 1:
        executor = ProcessPoolExecutor(max_workers=workers)
    try:
        for generation in range(1, generations + 1):
            gen_started = time.perf_counter()
            seeds = [seed_rng.randrange(0, 2**31) for _ in range(games_per_individual)]
            tasks = [
                (genome, baseline_genome, seeds, max_turns)
                for genome in population
            ]
            if executor is not None:
                results = list(executor.map(_evaluate_task, tasks))
            else:
                results = [_evaluate_task(task) for task in tasks]

            ranking = sorted(
                range(len(population)),
                key=lambda i: results[i]["fitness"],
                reverse=True,
            )
            top = ranking[0]
            if best_result is None or results[top]["fitness"] > best_result["fitness"]:
                best_genome = dict(population[top])
                best_result = dict(results[top])
                best_generation = generation
                save_best(generation)

            mean_fitness = sum(r["fitness"] for r in results) / len(results)
            mean_win_rate = sum(r["win_rate"] for r in results) / len(results)
            errors = [e for r in results for e in r.get("errors", [])]
            if verbose:
                print(
                    f"gen {generation:>3}/{generations} | "
                    f"best fit={results[top]['fitness']:.4f} "
                    f"win={results[top]['win_rate']:.3f} | "
                    f"mean fit={mean_fitness:.4f} mean win={mean_win_rate:.3f} | "
                    f"gen_time={time.perf_counter() - gen_started:.1f}s"
                    + (f" | errors={len(errors)}" if errors else ""),
                    flush=True,
                )

            if generation == generations:
                break
            # 基线始终保留一个位置，保证“继续训练”不会因为噪声把已有效果回退。
            new_population: list[dict[str, float]] = [dict(baseline_genome)]
            for index in ranking[:elite_size]:
                candidate = dict(population[index])
                if candidate != baseline_genome:
                    new_population.append(candidate)
            new_population = new_population[:population_size]
            while len(new_population) < population_size:
                parent_a = _tournament(population, results, rng)
                parent_b = _tournament(population, results, rng)
                child = _crossover(parent_a, parent_b, rng)
                child = _mutate(child, rng, mutation_rate, mutation_scale)
                new_population.append(child)
            population = new_population
        completed = True

        # 最终用一组全新的验证对局再比较候选，避免把偶然赢了一两局的
        # “幸运个体”当成训练结果。
        candidates: list[dict[str, float]] = [dict(baseline_genome)]
        for genome in [dict(best_genome)] + [
            dict(population[index]) for index in ranking[: min(4, len(ranking))]
        ]:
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
            best_genome = candidates[winner]
            best_result = dict(validation_results[winner])
            best_result["validation"] = True
            best_generation = generations
            save_best(generations)
            if verbose:
                print(
                    f"验证：{len(candidates)} 个候选 × {validation_games} 局 | "
                    f"最优 fit={best_result.get('fitness'):.4f} "
                    f"win={best_result.get('win_rate'):.3f}",
                    flush=True,
                )
    except KeyboardInterrupt:
        if verbose:
            print("训练被中断，正在保存当前最优参数…", flush=True)
    finally:
        if executor is not None:
            executor.shutdown(wait=True)

    if best_result is None:
        best_result = {"fitness": 0.0, "win_rate": 0.0}
    if out_written and verbose:
        print(
            f"已保存最优参数：{out_path} | 第 {best_generation} 代 | "
            f"fit={best_result.get('fitness')} win={best_result.get('win_rate')} | "
            f"总耗时={time.perf_counter() - started:.1f}s",
            flush=True,
        )
    return {
        "best_genome": best_genome,
        "best_result": best_result,
        "best_generation": best_generation,
        "out_path": str(out_path),
        "baseline": baseline_genome,
        "completed": completed,
    }

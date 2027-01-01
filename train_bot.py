"""后台 (μ+λ) 进化策略训练人机参数（无渲染、无网络、无界面）。

示例：
    python train_bot.py --generations 15 --population 24 --offspring 24 --games 12

训练会读写 server/bot_params.json。服务器运行时也会读取这个文件。
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "server" / "bot_params.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="WarOfChronos 人机参数 (μ+λ) 进化策略训练（无头对局）"
    )
    parser.add_argument("--generations", type=int, default=15,
                        help="进化代数，默认 15")
    parser.add_argument("--population", "--mu", dest="population",
                        type=int, default=24,
                        help="父代数量 μ（原种群规模），默认 24")
    parser.add_argument("--offspring", "--lambda", dest="offspring",
                        type=int, default=None,
                        help="子代数量 λ，默认等于 μ")
    parser.add_argument("--games", type=int, default=12,
                        help="每个个体每代的对局数（左右手各半），默认 12")
    parser.add_argument("--workers", type=int, default=None,
                        help="并行进程数；默认等于 μ+λ（每代所有父代和子代同时提交）")
    parser.add_argument("--seed", type=int, default=1, help="随机种子")
    parser.add_argument("--max-turns", type=int, default=150,
                        help="单局最大回合数（超时按总部血量判胜），默认 150")
    parser.add_argument("--mutation-rate", type=float, default=0.25,
                        help="每个基因的变异概率，默认 0.25")
    parser.add_argument("--mutation-scale", type=float, default=0.08,
                        help="变异幅度（相对参数取值区间），默认 0.08")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="参数输出文件，默认 server/bot_params.json")
    parser.add_argument("--baseline", type=Path, default=None,
                        help="第一代对手参数；后续每代读取 out 中的上一代冠军，默认从 out 现有文件开始")
    parser.add_argument("--init", type=Path, default=None,
                        help="初始种群种子参数文件；默认使用 baseline")
    parser.add_argument("--debug", action="store_true",
                        help="在 DEBUG 规则下训练（彩蛋牌、12 行动点槽）；默认用正式规则")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.offspring is None:
        args.offspring = args.population
    if args.workers is None:
        args.workers = args.population + args.offspring
    # 必须在导入 game / server 模块之前设置：Cards.py 会在 import 时根据 DEBUG
    # 决定牌池（彩蛋牌、牌池翻倍）。
    os.environ["WOC_DEBUG"] = "1" if args.debug else "0"

    from server.bot_trainer import run_evolution

    print(
        f"开始 (μ+λ) 进化训练：代数={args.generations} 父代μ={args.population} "
        f"子代λ={args.offspring} 每代每人对局={args.games} 进程={args.workers} "
        f"规则={'DEBUG' if args.debug else '正式'}",
        flush=True,
    )
    print(f"参数输出：{args.out}", flush=True)
    print("训练在后台无渲染运行；按 Ctrl+C 可中断并保存当前最优参数。", flush=True)
    result = run_evolution(
        generations=args.generations,
        population_size=args.population,
        offspring_size=args.offspring,
        games_per_individual=args.games,
        workers=args.workers,
        seed=args.seed,
        max_turns=args.max_turns,
        out_path=args.out,
        baseline_path=args.baseline,
        init_path=args.init,
        mutation_rate=args.mutation_rate,
        mutation_scale=args.mutation_scale,
    )
    print(
        f"完成：最优来自第 {result['best_generation']} 代，"
        f"fitness={result['best_result'].get('fitness')}，"
        f"win_rate={result['best_result'].get('win_rate')}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

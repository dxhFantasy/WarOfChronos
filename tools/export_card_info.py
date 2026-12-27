"""从 game/Cards.py 生成可供前端使用的 card_info.json。

用法：
    python tools/export_card_info.py
    python tools/export_card_info.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from game.CardInfo import BuildCardInfo  # noqa: E402

DEFAULT_OUT = ROOT / "frontend" / "js" / "card_info.json"


def render() -> str:
    data = BuildCardInfo()
    return json.dumps(data, ensure_ascii=False, indent=4) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 WarOfChronos 前端卡牌数据")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true",
                        help="只检查文件是否与 Cards.py 同步，不写入")
    args = parser.parse_args()

    content = render()
    out: Path = args.out
    if args.check:
        current = out.read_text(encoding="utf-8") if out.is_file() else None
        if current != content:
            print(f"卡牌数据不同步：{out}")
            print("请运行：python tools/export_card_info.py")
            return 1
        print(f"卡牌数据已同步：{out}")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    print(f"已写入 {out}（{len(BuildCardInfo())} 张牌）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

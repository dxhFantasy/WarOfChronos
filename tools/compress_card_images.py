"""把 assets/cards 下的卡图压缩成适合网页渲染的小尺寸 WebP。

用法：
    python tools/compress_card_images.py
    python tools/compress_card_images.py --quality 82 --max-width 480 --max-height 640
    python tools/compress_card_images.py --keep-source   # 保留原始 PNG（默认删除）
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
CARDS_DIR = ROOT / "assets" / "cards"


def prepare_image(img: Image.Image, max_width: int, max_height: int) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        alpha = rgba.getchannel("A")
        if alpha.getextrema() == (255, 255):
            img = rgba.convert("RGB")
        else:
            img = rgba
    elif img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
    return img


def convert_file(src: Path, quality: int, max_width: int, max_height: int,
                 keep_source: bool) -> tuple[int, int]:
    with Image.open(src) as img:
        prepared = prepare_image(img, max_width, max_height)
        out = src.with_suffix(".webp")
        prepared.save(out, "WEBP", quality=quality, method=6)
    before = src.stat().st_size
    after = out.stat().st_size
    if not keep_source:
        src.unlink()
    return before, after


def main() -> int:
    parser = argparse.ArgumentParser(description="压缩 WarOfChronos 卡图")
    parser.add_argument("--dir", type=Path, default=CARDS_DIR)
    parser.add_argument("--quality", type=int, default=82)
    parser.add_argument("--max-width", type=int, default=480)
    parser.add_argument("--max-height", type=int, default=640)
    parser.add_argument("--keep-source", action="store_true",
                        help="保留原始 png/jpg 文件（默认在生成 WebP 后删除源文件）")
    args = parser.parse_args()

    sources = sorted(
        p for p in args.dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )
    if not sources:
        print(f"没有找到可压缩的图片：{args.dir}")
        return 0

    total_before = total_after = 0
    for src in sources:
        before, after = convert_file(
            src, args.quality, args.max_width, args.max_height, args.keep_source
        )
        total_before += before
        total_after += after
        out = src.with_suffix(".webp")
        print(f"{src.name:>10} {before/1024:9.1f} KB -> {out.name} {after/1024:9.1f} KB")

    print(
        f"合计：{total_before/1024/1024:.2f} MB -> "
        f"{total_after/1024/1024:.2f} MB（{len(sources)} 张）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

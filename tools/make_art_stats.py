#!/usr/bin/env python3
"""Bake the Tab Stats row pictures. Run: uv run --with pillow python tools/make_art_stats.py

The board draws each row's character at 48 px, which is the art's own size, so the files are
the board's art unscaled (checked to be an exact x6 upscale first). Output: mods/chibi-stats/art/<who>-working-48.png.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "design/board/art"
OUT = ROOT / "mods/chibi-stats/art"
WHO = ["claude", "gpt", "gemini", "deepseek", "opencode", "muse", "glm", "kimi", "minimax", "qwen"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for who in WHO:
        im = Image.open(SRC / f"c2-{who}-working.png").convert("RGBA")
        w, h = im.size
        assert w % 48 == 0 and w == h, im.size
        k = w // 48
        small = im.resize((48, 48), Image.NEAREST)
        assert small.resize(im.size, Image.NEAREST).tobytes() == im.tobytes(), f"{who}: not an exact x{k} upscale"
        small.save(OUT / f"{who}-working-48.png", optimize=True)
    print(f"baked {len(WHO)} pictures into {OUT}")


if __name__ == "__main__":
    main()

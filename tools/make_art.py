#!/usr/bin/env python3
"""Bake the Chibi sidebar art. Run: uv run --with pillow python tools/make_art.py

The app scales pictures smoothly, so pixel art is baked at the exact size it is drawn:
  cast   <who>-<pose>-144.png and -96.png : 48 px art, nearest-neighbour x3 and x2
  hearts heart-<5h><week>.png, heart-all-<week>.png : 8x6 art at x2 (16x12); 0 to 4 quarters full
  scene  scene-<time>.png                 : 360x225 art at x6 (2160x1350), shown "cover":
         exact at 1440x900 (4 px per art pixel), a clean downscale at 1920x1080
  blur   blur-<time>.png, tab-<time>.png : a blurred, darkened copy of the scene that terminals
         and panels show instead of a live blur, which the app cannot do. Same recipe as the board:
         blur 20, saturate 150%, brightness per time. 360x225 keeps the window's aspect, because
         the app fits a picture inside its box and would leave bars on a stretched one.
  empty  empty-<time>.png                : the same glass, as dark as a terminal shows it: the screen with no space
         open, and the gaps between panes
Input: design/board/art (the approved board art). Output: mods/chibi-sidebar/art.
"""
import sys
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "design/board/art"
OUT = ROOT / "mods/chibi-sidebar/art"
WHO = ["claude", "gpt", "gemini", "deepseek", "opencode", "muse", "glm", "kimi", "minimax", "qwen"]
POSES = ["working", "needs", "done", "sleep", "empty"]
BRIGHTNESS = {"dawn": .46, "day": .40, "sunset": .58, "night": .95, "late": 1.15}  # as board gen4.py BR
PINK, TEAL, OFF = (0xff, 0x8f, 0xb3), (0x5f, 0xe3, 0xda), (255, 255, 255, 51)  # off: white at 20%
HEART = [".XX..XX.", "XXXXXXXX", "XXXXXXXX", ".XXXXXX.", "..XXXX..", "...XX..."]


def unscale(im, k):
    """The art behind a nearest-neighbour upscale by k, checked to be exact."""
    w, h = im.size
    assert w % k == 0 and h % k == 0, im.size
    small = im.resize((w // k, h // k), Image.NEAREST)
    assert small.resize(im.size, Image.NEAREST).tobytes() == im.tobytes(), "not an exact upscale"
    return small


def cast():
    for who in WHO:
        for pose in POSES:
            art = unscale(Image.open(SRC / f"c2-{who}-{pose}.png").convert("RGBA"), 6)
            assert art.size == (48, 48)
            for size in (144, 96):
                art.resize((size, size), Image.NEAREST).save(OUT / f"{who}-{pose}-{size}.png", optimize=True)


def heart(left, right, lc, rc):
    """One heart, each half filled from its tip: 0 to 4 quarters."""
    top = {0: 6, 1: 4, 2: 3, 3: 2, 4: 0}  # the first filled row
    art = Image.new("RGBA", (8, 6), (0, 0, 0, 0))
    for y, row in enumerate(HEART):
        for x, c in enumerate(row):
            if c == "X":
                level, color = (left, lc) if x < 4 else (right, rc)
                art.putpixel((x, y), (*color, 255) if y >= top[level] else OFF)
    return art.resize((16, 12), Image.NEAREST)


def hearts():
    for old in OUT.glob("heart-*.png"):
        old.unlink()
    for a in range(5):
        heart(a, a, TEAL, TEAL).save(OUT / f"heart-all-{a}.png", optimize=True)
        for b in range(5):
            heart(a, b, PINK, TEAL).save(OUT / f"heart-{a}{b}.png", optimize=True)


def scenes():
    for k, b in BRIGHTNESS.items():
        im = Image.open(SRC / f"scene-{k}.png").convert("RGB")
        art = unscale(im, 4)
        assert art.size == (360, 225)
        art.resize((2160, 1350), Image.NEAREST).save(OUT / f"scene-{k}.png", optimize=True)
        s = im.resize((360, 225), Image.BILINEAR).filter(ImageFilter.GaussianBlur(5))  # blur 20 at 1440 wide
        s = ImageEnhance.Brightness(ImageEnhance.Color(s).enhance(1.5)).enhance(b)
        s.save(OUT / f"blur-{k}.png", optimize=True)
        Image.blend(s, Image.new("RGB", s.size, (13, 14, 30)), .5).save(OUT / f"empty-{k}.png", optimize=True)  # behind the panes
        glass = Image.alpha_composite(s.convert("RGBA"), Image.new("RGBA", s.size, (20, 22, 46, round(.42 * 255))))
        glass.convert("RGB").save(OUT / f"tab-{k}.png", optimize=True)  # blur under the board's glass tint, for the tab bar


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    cast(); hearts(); scenes()
    print(f"wrote {len(list(OUT.glob('*.png')))} files to {OUT}")

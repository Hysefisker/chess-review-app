"""Draw the app icon: a knight on a rounded tile of four board squares.

Writes chessreview/static/icon.ico (for the desktop shortcut) and icon.png (the
favicon and header logo). Needs Pillow. Run from the project folder:
    python tools/make_icon.py [path/to/font.ttf]
The font must have the chess knight (U+265E); the first one found below is used.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = [
    "C:/Windows/Fonts/seguisym.ttf",                         # Windows: Segoe UI Symbol
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
]
S = 1024
LIGHT, DARK = (238, 225, 196), (118, 150, 86)


def font_path() -> str:
    for p in sys.argv[1:] + FONTS:
        if Path(p).exists():
            return p
    sys.exit("No font with a chess knight found; pass one: python tools/make_icon.py FONT.ttf")


def main() -> None:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    tile = Image.new("RGBA", (S, S))
    td = ImageDraw.Draw(tile)
    half = S // 2
    for i in range(2):
        for j in range(2):
            td.rectangle([i * half, j * half, (i + 1) * half, (j + 1) * half],
                         fill=LIGHT if (i + j) % 2 == 0 else DARK)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=200, fill=255)
    img.paste(tile, (0, 0), mask)

    glyph = "\u265E"
    font = ImageFont.truetype(font_path(), 100)
    l, t, r, b = font.getbbox(glyph)
    font = ImageFont.truetype(font.path, int(100 * 760 / max(r - l, b - t)))  # knight ~760 px tall
    l, t, r, b = ImageDraw.Draw(img).textbbox((0, 0), glyph, font=font)
    x, y = (S - (r - l)) / 2 - l, (S - (b - t)) / 2 - t

    # soft shadow, then a light outline so the knight reads on both square colours
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((x + 14, y + 22), glyph, font=font, fill=(0, 0, 0, 140))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img, Image.composite(shadow, Image.new("RGBA", (S, S), (0, 0, 0, 0)), mask))
    ImageDraw.Draw(img).text((x, y), glyph, font=font, fill=(32, 30, 28),
                             stroke_width=22, stroke_fill=(250, 246, 236))

    out = Path(__file__).resolve().parent.parent / "chessreview" / "static" / "icon"
    img.save(out.with_suffix(".ico"), sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
    img.resize((256, 256), Image.LANCZOS).save(out.with_suffix(".png"))
    print("wrote", out.with_suffix(".ico"), "and", out.with_suffix(".png"), "using", font.path)


if __name__ == "__main__":
    main()

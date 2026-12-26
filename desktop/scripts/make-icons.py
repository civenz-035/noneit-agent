"""Regenerate desktop icons (Precision Workspace: cobalt square, white N).

    .venv/bin/python desktop/scripts/make-icons.py
"""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
BUILD = ROOT / "build"
ACCENT = (27, 90, 214, 255)
INK = (22, 25, 28, 255)
PAPER = (245, 246, 244, 255)


def draw_mark(size: int, background=ACCENT, glyph=PAPER, rounded=True) -> Image.Image:
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if background is not None:
        if rounded:
            d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=background)
        else:
            d.rectangle((0, 0, s - 1, s - 1), fill=background)
    stroke = int(s * 0.095)
    left = int(s * 0.31)
    right = int(s * 0.69)
    top = int(s * 0.27)
    bottom = int(s * 0.73)
    d.line([(left, bottom), (left, top)], fill=glyph, width=stroke)
    d.line([(right, top), (right, bottom)], fill=glyph, width=stroke)
    d.line([(left, top), (right, bottom)], fill=glyph, width=stroke)
    cap = stroke // 2
    for x, y in ((left, top), (left, bottom), (right, top), (right, bottom)):
        d.ellipse((x - cap, y - cap, x + cap, y + cap), fill=glyph)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)

    icon = draw_mark(512)
    icon.save(BUILD / "icon.png")
    draw_mark(1024).save(ASSETS / "icon.png")

    ico_sizes = [256, 128, 64, 48, 32, 16]
    icon.save(BUILD / "icon.ico", sizes=[(n, n) for n in ico_sizes])

    # Tray: colour mark on Windows/Linux, monochrome template on macOS.
    draw_mark(32).save(ASSETS / "tray.png")
    template = draw_mark(16, background=None, glyph=(0, 0, 0, 255), rounded=False)
    template.save(ASSETS / "trayTemplate.png")
    template2 = draw_mark(32, background=None, glyph=(0, 0, 0, 255), rounded=False)
    template2.save(ASSETS / "trayTemplate@2x.png")

    # Linux icon directory expects name-based sizes.
    icons_dir = BUILD / "icons"
    icons_dir.mkdir(exist_ok=True)
    for n in (16, 32, 48, 64, 128, 256, 512):
        draw_mark(n).save(icons_dir / f"{n}x{n}.png")

    print("icons written to", BUILD, "and", ASSETS)


if __name__ == "__main__":
    main()

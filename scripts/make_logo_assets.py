"""Regenerate every app icon / logo from the single brand source.

Source of truth: assets/brand/logo.png (1024x1024)
Targets: web favicon + brand mark, desktop icons/tray + start page mark,
mobile icon/adaptive/splash/favicon.

    .venv/Scripts/python.exe scripts/make_logo_assets.py
"""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "assets" / "brand" / "logo.png"
WEB = ROOT / "web"
DESKTOP = ROOT / "desktop"
MOBILE = ROOT / "mobile" / "assets" / "images"

ICONOGRAPHY_SIZES = (16, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (256, 128, 64, 48, 32, 16)


def _load() -> Image.Image:
    image = Image.open(SOURCE).convert("RGBA")
    if image.size != (1024, 1024):
        image = ImageOps.fit(image, (1024, 1024), Image.LANCZOS)
    return image


def _resize(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.LANCZOS)


def _template(image: Image.Image, size: int) -> Image.Image:
    """macOS menu-bar template: black silhouette with luminance-based alpha."""
    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    alpha = gray.point(lambda v: max(0, min(255, (v - 70) * 255 // 120)))
    black = Image.new("RGBA", image.size, (0, 0, 0, 0))
    black.putalpha(alpha)
    return _resize(black, size)


def build_web(logo: Image.Image) -> None:
    (WEB / "assets").mkdir(parents=True, exist_ok=True)
    _resize(logo, 512).save(WEB / "assets" / "logo.png", optimize=True)
    _resize(logo, 64).save(WEB / "favicon.png", optimize=True)
    _resize(logo, 180).save(WEB / "apple-touch-icon.png", optimize=True)


def build_desktop(logo: Image.Image) -> None:
    assets = DESKTOP / "assets"
    build = DESKTOP / "build"
    icons = build / "icons"
    assets.mkdir(parents=True, exist_ok=True)
    icons.mkdir(parents=True, exist_ok=True)

    _resize(logo, 1024).save(assets / "icon.png", optimize=True)
    _resize(logo, 512).save(build / "icon.png", optimize=True)
    _resize(logo, 512).save(
        build / "icon.ico",
        sizes=[(n, n) for n in ICO_SIZES],
    )
    for size in ICONOGRAPHY_SIZES:
        _resize(logo, size).save(icons / f"{size}x{size}.png", optimize=True)

    _resize(logo, 32).save(assets / "tray.png", optimize=True)
    _template(logo, 16).save(assets / "trayTemplate.png", optimize=True)
    _template(logo, 32).save(assets / "trayTemplate@2x.png", optimize=True)

    _update_start_page(logo)


def _update_start_page(logo: Image.Image) -> None:
    start_page = DESKTOP / "src" / "shell" / "start.html"
    if not start_page.exists():
        return
    buf = io.BytesIO()
    _resize(logo, 64).save(buf, format="PNG", optimize=True)
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    html = start_page.read_text(encoding="utf-8")
    img = f'<img class="brand-mark" src="{uri}" alt="" width="28" height="28" />'
    if '<img class="brand-mark"' in html:
        html = re.sub(r'<img class="brand-mark"[^>]*/>', lambda _m: img, html, count=1)
    else:
        html = re.sub(
            r'<span class="brand-mark" aria-hidden="true">[^<]*</span>',
            lambda _m: img,
            html,
            count=1,
        )
    start_page.write_text(html, encoding="utf-8")


def build_mobile(logo: Image.Image) -> None:
    MOBILE.mkdir(parents=True, exist_ok=True)

    _resize(logo, 1024).save(MOBILE / "icon.png", optimize=True)

    foreground = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    badge = _resize(logo, 704)
    foreground.alpha_composite(badge, ((1024 - 704) // 2, (1024 - 704) // 2))
    foreground.save(MOBILE / "android-icon-foreground.png", optimize=True)

    Image.new("RGBA", (1024, 1024), (11, 11, 11, 255)).save(
        MOBILE / "android-icon-background.png", optimize=True
    )
    _monochrome(logo, 1024).save(MOBILE / "android-icon-monochrome.png", optimize=True)
    _resize(logo, 512).save(MOBILE / "splash-icon.png", optimize=True)
    _resize(logo, 64).save(MOBILE / "favicon.png", optimize=True)


def _monochrome(logo: Image.Image, size: int) -> Image.Image:
    gray = ImageOps.grayscale(logo)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    alpha = gray.point(lambda v: max(0, min(255, (v - 70) * 255 // 120)))
    white = Image.new("RGBA", logo.size, (255, 255, 255, 0))
    white.putalpha(alpha)
    return _resize(white, size)


def main() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"missing brand source: {SOURCE}")
    logo = _load()
    build_web(logo)
    build_desktop(logo)
    build_mobile(logo)
    print("logo assets written from", SOURCE)


if __name__ == "__main__":
    main()

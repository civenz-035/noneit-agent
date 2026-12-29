"""Brand logo assets stay in sync across web, desktop and mobile."""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def _size(rel: str) -> tuple[int, int]:
    with Image.open(ROOT / rel) as image:
        return image.size


def test_brand_source_exists():
    assert _size("assets/brand/logo.png") == (1024, 1024)


def test_web_uses_brand_logo():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'rel="icon"' in html and "/ui/favicon.png" in html
    assert "/ui/assets/logo.png" in html
    assert 'class="brand-mark"' in html
    assert _size("web/favicon.png") == (64, 64)
    assert _size("web/apple-touch-icon.png") == (180, 180)
    assert _size("web/assets/logo.png") == (512, 512)


def test_desktop_icons_come_from_brand_logo():
    assert _size("desktop/assets/icon.png") == (1024, 1024)
    assert _size("desktop/build/icon.png") == (512, 512)
    assert (ROOT / "desktop" / "build" / "icon.ico").exists()
    for size in (16, 32, 48, 64, 128, 256, 512):
        assert _size(f"desktop/build/icons/{size}x{size}.png") == (size, size)
    assert _size("desktop/assets/tray.png") == (32, 32)
    assert _size("desktop/assets/trayTemplate.png") == (16, 16)
    assert _size("desktop/assets/trayTemplate@2x.png") == (32, 32)

    start = (ROOT / "desktop" / "src" / "shell" / "start.html").read_text(encoding="utf-8")
    assert '<img class="brand-mark"' in start
    assert "data:image/png;base64," in start
    assert '<span class="brand-mark"' not in start


def test_mobile_icons_come_from_brand_logo():
    assert _size("mobile/assets/images/icon.png") == (1024, 1024)
    assert _size("mobile/assets/images/android-icon-foreground.png") == (1024, 1024)
    assert _size("mobile/assets/images/splash-icon.png") == (512, 512)
    assert _size("mobile/assets/images/favicon.png") == (64, 64)
    with Image.open(ROOT / "mobile/assets/images/android-icon-foreground.png") as fg:
        assert fg.mode == "RGBA"
        assert fg.getpixel((0, 0))[3] == 0

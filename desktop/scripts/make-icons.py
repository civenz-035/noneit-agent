"""Regenerate app icons from assets/brand/logo.png.

Thin wrapper around scripts/make_logo_assets.py so the desktop icon script stays
the single entry point documented in desktop/README.md while the brand logo is
the single source of truth for web, desktop and mobile icons.

    .venv/bin/python desktop/scripts/make-icons.py
"""

from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[2]
runpy.run_path(str(ROOT / "scripts" / "make_logo_assets.py"), run_name="__main__")

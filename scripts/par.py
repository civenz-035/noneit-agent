#!/usr/bin/env python3
"""Launcher for the `par` CLI when invoked from outside the repository root."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from par.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

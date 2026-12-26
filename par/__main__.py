"""Allow `python -m par` to launch the CLI."""
from __future__ import annotations

from par.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

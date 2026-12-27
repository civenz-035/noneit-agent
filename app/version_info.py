"""Runtime version info, read once from the repo-root VERSION file.

The VERSION file is the single source of truth for the whole monorepo
(scripts/version_sync.js writes it and propagates it to every manifest).
The backend reads it lazily so it works no matter which directory the
process was started from, and caches the result.
"""

import functools
from pathlib import Path

_FALLBACK_VERSION = "0.0.0"

_SEARCH_ROOTS = (
    # Normal case: repo root is the process working directory or an ancestor.
    *Path.cwd().parents,
    Path.cwd(),
    # Fallback: relative to this file (app/version_info.py -> repo root).
    Path(__file__).resolve().parent.parent,
)


@functools.lru_cache(maxsize=1)
def app_version() -> str:
    """Return the version from the repo-root VERSION file, or a fallback."""
    for root in _SEARCH_ROOTS:
        version_file = root / "VERSION"
        try:
            raw = version_file.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if raw:
            return raw
    return _FALLBACK_VERSION

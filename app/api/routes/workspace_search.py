"""Fast recursive filename search inside the workspace (Files panel filter).

Bounded so a query over a tree that contains ``.venv`` or ``node_modules``
cannot walk the whole disk: heavy directories are skipped, depth and the
number of scanned entries are capped, and results are returned in tree order
(dirs first, then files, both alphabetically). Paths never leave the
workspace root — the same sandbox helper as the tree/file endpoints is used.
"""
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.routes.workspace import _root_and_candidate
from app.security import Role, require_auth

router = APIRouter()

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
MAX_RESULTS = 200
MAX_DEPTH = 10
MAX_SCANNED = 5_000


def _walk(target: Path, needle: str, matches: List[Dict[str, Any]], state: dict, depth: int) -> None:
    if depth > MAX_DEPTH or state["scanned"] >= MAX_SCANNED:
        state["limit_hit"] = True
        return
    try:
        items = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except (OSError, PermissionError):
        return
    for item in items:
        if state["scanned"] >= MAX_SCANNED:
            state["limit_hit"] = True
            return
        state["scanned"] += 1
        rel = item.relative_to(state["root"]).as_posix()
        if needle in item.name.lower():
            matches.append({"path": rel, "name": item.name, "type": "dir" if item.is_dir() else "file"})
            if len(matches) >= MAX_RESULTS:
                state["limit_hit"] = True
                return
        if item.is_dir() and item.name not in SKIP_DIRS:
            _walk(item, needle, matches, state, depth + 1)


@router.get("/agent/workspace/search", dependencies=[Depends(require_auth(Role.READER))])
def search_workspace_files(query: str = Query(..., min_length=1, max_length=120)) -> Dict[str, Any]:
    """Case-insensitive filename search, sandboxed to WORKSPACE_ROOT."""
    root, candidate = _root_and_candidate(".")
    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail="workspace root is not a directory")
    needle = query.strip().lower()
    if not needle:
        return {"root": str(root), "matches": [], "limit_hit": False}
    matches: List[Dict[str, Any]] = []
    state = {"root": root, "scanned": 0, "limit_hit": False}
    try:
        _walk(candidate, needle, matches, state, 0)
    except RecursionError:
        state["limit_hit"] = True
    return {
        "root": str(root),
        "matches": matches,
        "limit_hit": state["limit_hit"],
    }

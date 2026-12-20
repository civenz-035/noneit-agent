"""Fast recursive filename search inside the workspace (Files panel filter).

Bounded so a query over a tree that contains ``.venv`` or ``node_modules``
cannot walk the whole disk: heavy directories are skipped, depth and the
number of scanned entries are capped, and results are returned in tree order
(dirs first, then files, both alphabetically). Paths never leave the
workspace root — the same sandbox helper as the tree/file endpoints is used.

Supports ``session_id`` and ``target`` parameters for SSH workspace search
(100% backward compatible when omitted).
"""
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.routes.workspace import _root_and_candidate
from app.api.routes.workspace_shared import resolve_session_backend
from app.security import Role, require_auth
from app.workspace import get_shared_ssh_pool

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
async def search_workspace_files(
    query: str = Query(..., min_length=1, max_length=120),
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Case-insensitive filename search, sandboxed to workspace.
    
    Supports ``session_id`` and ``target`` for SSH workspace search.
    Falls back to local ``WORKSPACE_ROOT`` when omitted (100% backward compatible).
    """
    needle = query.strip().lower()
    if not needle:
        return {"root": "", "matches": [], "limit_hit": False}
    
    # SSH workspace search
    if session_id or target:
        try:
            backend, target_obj, is_default = resolve_session_backend(
                session_id=session_id,
                target_spec=target,
                pool=get_shared_ssh_pool(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        
        if backend.kind == "ssh":
            try:
                resolved_root = await backend.resolve_display_path(".")
                matches = await backend.search_text(needle, path=".", max_matches=MAX_RESULTS)
            except Exception as exc:
                stage = getattr(exc, "stage", "connect")
                detail = getattr(exc, "message", str(exc))
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to search remote '{target_obj.display_uri}' [{stage}]: {detail}",
                )
            
            # Format matches for UI
            formatted = [
                {"path": m, "name": m.split("/")[-1] if "/" in m else m, "type": "file"}
                for m in matches
            ]
            return {
                "root": resolved_root,
                "matches": formatted,
                "limit_hit": len(matches) >= MAX_RESULTS,
            }
        
        # Local backend via session/target
        root = Path(backend.root_path).resolve()
        if not root.is_dir():
            raise HTTPException(status_code=404, detail="workspace root is not a directory")
        
        matches: List[Dict[str, Any]] = []
        state = {"root": root, "scanned": 0, "limit_hit": False}
        try:
            _walk(root, needle, matches, state, 0)
        except RecursionError:
            state["limit_hit"] = True
        return {
            "root": str(root),
            "matches": matches,
            "limit_hit": state["limit_hit"],
        }
    
    # Default local behavior (backward compatible)
    root, candidate = _root_and_candidate(".")
    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail="workspace root is not a directory")
    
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

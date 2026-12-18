"""Workspace file API — attach files, browse the tree, and open a folder.

The Web UI Files panel reads the tree with ``/agent/workspace/tree``, the
composer's "open folder" picker navigates the machine with
``/agent/workspace/browse`` (ADMIN), and ``/agent/workspace/root`` switches
WORKSPACE_ROOT at runtime via the settings overlay.
"""
import os
import string
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.config import get_settings
from app.security import Role, require_auth
from app.settings_store import clear_override, load_overrides, set_override

router = APIRouter()

# One attached file is capped so a huge log cannot blow up the prompt.
MAX_ATTACH_BYTES = 64_000


def _entry(item: Path) -> Dict[str, Any]:
    try:
        stat = item.stat()
    except OSError:
        stat = None
    return {
        "name": item.name,
        "type": "dir" if item.is_dir() else "file",
        "size": stat.st_size if stat and item.is_file() else 0,
    }


def _sorted_entries(target: Path) -> List[Dict[str, Any]]:
    try:
        items = list(target.iterdir())
    except (OSError, PermissionError):
        return []
    entries = [_entry(item) for item in items]
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return entries


def _looks_binary(chunk: bytes) -> bool:
    """Heuristic: NUL bytes or a text-decode of the sample with runs of \ufffd."""
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _root_and_candidate(path: str) -> tuple:
    root = get_settings().workspace_root.resolve()
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="path must stay inside the workspace"
        )
    return root, candidate


@router.get("/agent/workspace/file", dependencies=[Depends(require_auth(Role.READER))])
def read_workspace_file(path: str = Query(..., min_length=1)) -> Dict[str, Any]:
    """Return the text of one file inside WORKSPACE_ROOT (traversal-safe)."""
    root, candidate = _root_and_candidate(path)
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % path)

    raw = candidate.read_bytes()
    mtime = candidate.stat().st_mtime
    truncated = len(raw) > MAX_ATTACH_BYTES
    sample = raw[:MAX_ATTACH_BYTES]
    binary = _looks_binary(sample)
    return {
        "path": candidate.relative_to(root).as_posix(),
        "size": len(raw),
        "mtime": mtime,
        "truncated": truncated,
        "is_binary": binary,
        "content": "" if binary else sample.decode("utf-8", errors="replace"),
    }


class WorkspaceFileWriteRequest(BaseModel):
    path: str
    content: str
    expected_mtime: Optional[float] = None


# Editing is capped so a save cannot push an unbounded body through the API.
MAX_WRITE_BYTES = 2_000_000


@router.put("/agent/workspace/file", dependencies=[Depends(require_auth(Role.ADMIN))])
def write_workspace_file(request: WorkspaceFileWriteRequest) -> Dict[str, Any]:
    """Overwrite an existing text file inside WORKSPACE_ROOT (traversal-safe)."""
    raw_path = request.path.strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="path is required")
    root, candidate = _root_and_candidate(raw_path)
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % raw_path)
    stat = candidate.stat()
    if stat.st_size > MAX_ATTACH_BYTES:
        raise HTTPException(status_code=400, detail="file is too large to edit")
    if (
        request.expected_mtime is not None
        and abs(stat.st_mtime - request.expected_mtime) > 1e-6
    ):
        raise HTTPException(
            status_code=409,
            detail="file was modified on disk; reload before saving",
        )
    if _looks_binary(candidate.read_bytes()[:4096]):
        raise HTTPException(status_code=400, detail="binary files cannot be edited")
    payload = request.content.encode("utf-8")
    if len(payload) > MAX_WRITE_BYTES:
        raise HTTPException(status_code=413, detail="content is too large")
    candidate.write_bytes(payload)
    lines = request.content.splitlines()
    return {
        "path": candidate.relative_to(root).as_posix(),
        "size": len(payload),
        "lines": len(lines),
        "mtime": candidate.stat().st_mtime,
    }


@router.get("/agent/workspace/tree", dependencies=[Depends(require_auth(Role.READER))])
def list_workspace_tree(path: str = Query(".", min_length=0)) -> Dict[str, Any]:
    """List one directory of the workspace (traversal-safe), dirs first."""
    root, candidate = _root_and_candidate(path)
    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail="not a directory: %s" % path)
    return {
        "root": str(root),
        "path": candidate.relative_to(root).as_posix() or ".",
        "entries": _sorted_entries(candidate),
    }


@router.get("/agent/workspace/root", dependencies=[Depends(require_auth(Role.READER))])
def get_workspace_root() -> Dict[str, Any]:
    """Current workspace root and where it comes from (env or UI override)."""
    source = "override" if "WORKSPACE_ROOT" in load_overrides() else "env"
    return {"root": str(get_settings().workspace_root), "source": source}


class WorkspaceRootRequest(BaseModel):
    path: Optional[str] = None  # empty/None resets to the .env value


@router.post("/agent/workspace/root", dependencies=[Depends(require_auth(Role.ADMIN))])
def set_workspace_root(request: WorkspaceRootRequest) -> Dict[str, Any]:
    """Open a folder as the agent workspace (empty path = reset to .env)."""
    raw = (request.path or "").strip()
    if not raw:
        clear_override("WORKSPACE_ROOT")
        get_settings.cache_clear()
        return {"root": str(get_settings().workspace_root), "source": "env"}

    target = Path(os.path.expandvars(os.path.expanduser(raw))).resolve()
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="not a directory: %s" % raw)

    set_override("WORKSPACE_ROOT", str(target))
    get_settings.cache_clear()
    return {"root": str(get_settings().workspace_root), "source": "override"}


def _drives() -> List[Dict[str, Any]]:
    if os.name != "nt":
        return []
    return [
        {"name": "%s:\\" % letter, "type": "dir", "size": 0}
        for letter in string.ascii_uppercase
        if Path("%s:\\" % letter).exists()
    ]


@router.get("/agent/workspace/browse", dependencies=[Depends(require_auth(Role.ADMIN))])
def browse_filesystem(path: str = Query("", min_length=0)) -> Dict[str, Any]:
    """List an arbitrary directory so the picker can navigate the machine."""
    raw = path.strip()
    if not raw:
        target = Path.home().resolve()
    else:
        target = Path(os.path.expandvars(os.path.expanduser(raw))).resolve()
        if not target.is_dir():
            raise HTTPException(status_code=404, detail="not a directory: %s" % raw)

    if target.parent == target:  # filesystem root (e.g. C:\ on Windows)
        return {"path": str(target), "parent": None, "entries": _drives()}

    entries = _sorted_entries(target)
    return {"path": str(target), "parent": str(target.parent), "entries": entries}

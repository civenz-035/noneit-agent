"""Workspace file API — attach files, browse the tree, and open a folder.

The Web UI Files panel reads the tree with ``/agent/workspace/tree``, the
composer's "open folder" picker navigates local or remote SSH machines with
``/agent/workspace/browse`` (ADMIN), and ``/agent/workspace/root`` switches
WORKSPACE_ROOT at runtime via the settings overlay.

All file/tree/browse endpoints accept optional ``session_id`` and ad-hoc
``target`` (``local``, ``ssh:<node>``, or ``ssh://<node>:<root>``) parameters
while remaining 100% backward compatible when omitted.
"""
import os
import posixpath
import string
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.routes.workspace_shared import resolve_session_backend, workspace_payload
from app.config import get_settings
from app.security import Role, require_auth
from app.settings_store import clear_override, load_overrides, set_override
from app.workspace import assert_not_sensitive, get_shared_ssh_pool

router = APIRouter()

# One attached file is capped so a huge log cannot blow up the prompt.
MAX_ATTACH_BYTES = 64_000
# Editing is capped so a save cannot push an unbounded body through the API.
MAX_WRITE_BYTES = 2_000_000


def _entry(item: Path) -> Dict[str, Any]:
    try:
        stat = item.stat()
    except OSError:
        stat = None
    is_dir = item.is_dir()
    items = -1
    if is_dir:
        try:
            with os.scandir(item) as scan:
                items = sum(1 for _ in scan)
        except OSError:
            items = -1
    return {
        "name": item.name,
        "type": "dir" if is_dir else "file",
        "size": stat.st_size if stat and item.is_file() else 0,
        "mtime": stat.st_mtime if stat else 0.0,
        "items": items,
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
    """Heuristic: NUL bytes or a text-decode of the sample with invalid UTF-8."""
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


def _resolve_backend_or_400(
    session_id: Optional[str] = None,
    target: Optional[str] = None,
    root_override: Optional[str] = None,
):
    try:
        return resolve_session_backend(
            session_id=session_id,
            target_spec=target,
            root_override=root_override,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _normalize_rel_path(path: str) -> str:
    cleaned = (path or ".").replace("\\", "/").strip()
    if not cleaned or cleaned == ".":
        return "."
    norm = posixpath.normpath(cleaned)
    if norm.startswith("..") or norm.startswith("/"):
        raise HTTPException(
            status_code=400, detail="path must stay inside the workspace"
        )
    return norm


def _remote_parent(path_str: str) -> Optional[str]:
    norm = (path_str or "").replace("\\", "/").rstrip("/")
    if not norm or norm == "/":
        return None
    # Windows drive root like C: or /C:
    if len(norm) in (2, 3) and norm.endswith(":"):
        return None
    parent = posixpath.dirname(norm)
    if not parent or parent == norm:
        return None
    return parent


@router.get("/agent/workspace/file", dependencies=[Depends(require_auth(Role.READER))])
async def read_workspace_file(
    path: str = Query(..., min_length=1),
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Return the text of one file inside the active workspace (traversal-safe)."""
    if session_id or target:
        backend, target_obj, _is_default = _resolve_backend_or_400(
            session_id=session_id, target=target
        )
        if backend.kind == "ssh":
            rel = _normalize_rel_path(path)
            try:
                assert_not_sensitive(rel)
            except PermissionError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            try:
                st = await backend.stat(rel)
                if not st.exists or not st.is_file:
                    raise HTTPException(status_code=404, detail=f"not a file: {path}")
                raw = await backend.read_bytes(rel)
            except HTTPException:
                raise
            except PermissionError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to read remote file '{target_obj.display_uri}': {exc}",
                )
            truncated = len(raw) > MAX_ATTACH_BYTES
            sample = raw[:MAX_ATTACH_BYTES]
            binary = _looks_binary(sample)
            return {
                "path": rel,
                "size": len(raw),
                "mtime": st.mtime,
                "truncated": truncated,
                "is_binary": binary,
                "content": "" if binary else sample.decode("utf-8", errors="replace"),
            }

        root = Path(backend.root_path).resolve()
        candidate = (root / path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="path must stay inside the workspace"
            )
    else:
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
    session_id: Optional[str] = None
    target: Optional[str] = None


@router.put("/agent/workspace/file", dependencies=[Depends(require_auth(Role.ADMIN))])
async def write_workspace_file(request: WorkspaceFileWriteRequest) -> Dict[str, Any]:
    """Overwrite an existing text file inside the active workspace (traversal-safe)."""
    raw_path = request.path.strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="path is required")

    if request.session_id or request.target:
        backend, target_obj, _is_default = _resolve_backend_or_400(
            session_id=request.session_id, target=request.target
        )
        if backend.kind == "ssh":
            rel = _normalize_rel_path(raw_path)
            try:
                assert_not_sensitive(rel)
            except PermissionError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            try:
                st = await backend.stat(rel)
                if not st.exists or not st.is_file:
                    raise HTTPException(
                        status_code=404, detail=f"not a file: {raw_path}"
                    )
                if st.size > MAX_ATTACH_BYTES:
                    raise HTTPException(
                        status_code=400, detail="file is too large to edit"
                    )
                if (
                    request.expected_mtime is not None
                    and abs(st.mtime - request.expected_mtime) > 1e-6
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="file was modified on disk; reload before saving",
                    )
                existing = await backend.read_bytes(rel)
                if _looks_binary(existing[:4096]):
                    raise HTTPException(
                        status_code=400, detail="binary files cannot be edited"
                    )
                payload = request.content.encode("utf-8")
                if len(payload) > MAX_WRITE_BYTES:
                    raise HTTPException(status_code=413, detail="content is too large")
                await backend.write_bytes(rel, payload)
                new_st = await backend.stat(rel)
            except HTTPException:
                raise
            except (PermissionError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to write remote file '{target_obj.display_uri}': {exc}",
                )
            lines = request.content.splitlines()
            return {
                "path": rel,
                "size": len(payload),
                "lines": len(lines),
                "mtime": new_st.mtime,
            }

        root = Path(backend.root_path).resolve()
        candidate = (root / raw_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="path must stay inside the workspace"
            )
    else:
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
async def list_workspace_tree(
    path: str = Query(".", min_length=0),
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """List one directory of the active workspace (traversal-safe), dirs first."""
    if session_id or target:
        backend, target_obj, _is_default = _resolve_backend_or_400(
            session_id=session_id, target=target
        )
        if backend.kind == "ssh":
            rel = _normalize_rel_path(path)
            try:
                if not await backend.is_dir(rel):
                    raise HTTPException(
                        status_code=404, detail=f"not a directory: {path}"
                    )
                dir_entries = await backend.list_dir(rel, max_entries=500)
            except HTTPException:
                raise
            except (PermissionError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to list remote directory '{target_obj.display_uri}': {exc}",
                )
            entries = [
                {
                    "name": e.name,
                    "type": "dir" if e.is_dir else "file",
                    "size": e.size,
                    "mtime": getattr(e, "mtime", 0.0),
                    "items": getattr(e, "item_count", -1) if e.is_dir else -1,
                }
                for e in dir_entries
            ]
            entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
            return {
                "root": backend.display_uri,
                "path": rel,
                "entries": entries,
            }

        root = Path(backend.root_path).resolve()
        candidate = (root / (path or ".")).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="path must stay inside the workspace"
            )
    else:
        root, candidate = _root_and_candidate(path)

    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail="not a directory: %s" % path)
    return {
        "root": str(root),
        "path": candidate.relative_to(root).as_posix() or ".",
        "entries": _sorted_entries(candidate),
    }


@router.get("/agent/workspace", dependencies=[Depends(require_auth(Role.READER))])
async def get_active_workspace(
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Report the workspace backend a session/target actually resolves to."""
    backend, target_obj, is_default = _resolve_backend_or_400(
        session_id=session_id, target=target
    )
    source = "default"
    if target:
        source = "target"
    elif session_id:
        try:
            from app.memory import SQLiteSessionStore

            if SQLiteSessionStore().get_session_workspace(session_id) is not None:
                source = "session-bound"
        except Exception:
            pass
    if source == "default":
        source = "override" if "WORKSPACE_ROOT" in load_overrides() else "env"
    payload = workspace_payload(target_obj, is_default=is_default, backend=backend)
    payload.update({"source": source, "session_id": session_id})
    return payload


@router.get("/agent/workspace/root", dependencies=[Depends(require_auth(Role.READER))])
def get_workspace_root() -> Dict[str, Any]:
    """Current workspace root and where it comes from (env or UI override)."""
    source = "override" if "WORKSPACE_ROOT" in load_overrides() else "env"
    return {"root": str(get_settings().workspace_root), "source": source}


class WorkspaceRootRequest(BaseModel):
    path: Optional[str] = None  # empty/None resets to the .env value


@router.post("/agent/workspace/root", dependencies=[Depends(require_auth(Role.ADMIN))])
def set_workspace_root(request: WorkspaceRootRequest) -> Dict[str, Any]:
    """Open a folder as the global default workspace (empty path = reset to .env)."""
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
async def browse_filesystem(
    path: str = Query("", min_length=0),
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """List an arbitrary directory (local or SSH) for the folder picker."""
    raw = path.strip()

    if target or session_id:
        root_override = raw if raw else None
        backend, target_obj, _is_default = _resolve_backend_or_400(
            session_id=session_id,
            target=target,
            root_override=root_override,
        )
        if backend.kind == "ssh":
            try:
                # Resolve the actual remote absolute path
                resolved_path = await backend.resolve_display_path(".")
                if not await backend.is_dir("."):
                    raise HTTPException(
                        status_code=404,
                        detail=f"not a directory: {raw or backend.root_path}",
                    )
                dir_entries = await backend.list_dir(".", max_entries=500)
            except HTTPException:
                raise
            except (PermissionError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                # Extract stage info if available
                stage = getattr(exc, "stage", "connect")
                detail = getattr(exc, "message", str(exc))
                raise HTTPException(
                    status_code=502,
                    detail=f"Unable to browse remote '{target_obj.display_uri}' [{stage}]: {detail}",
                )
            entries = [
                {
                    "name": e.name,
                    "type": "dir" if e.is_dir else "file",
                    "size": e.size,
                    "mtime": getattr(e, "mtime", 0.0),
                    "items": getattr(e, "item_count", -1) if e.is_dir else -1,
                }
                for e in dir_entries
            ]
            entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
            
            # Return resolved absolute path with kind and node info
            return {
                "path": resolved_path,
                "parent": _remote_parent(resolved_path),
                "entries": entries,
                "kind": "ssh",
                "node": backend.node_id,
            }

        # Resolved to local backend (e.g. target=local or is_self bypass)
        target_path = Path(raw or backend.root_path).expanduser().resolve()
        if not target_path.is_dir():
            raise HTTPException(
                status_code=404, detail="not a directory: %s" % (raw or target_path)
            )
        if target_path.parent == target_path:
            return {"path": str(target_path), "parent": None, "entries": _drives()}
        return {
            "path": str(target_path),
            "parent": str(target_path.parent),
            "entries": _sorted_entries(target_path),
        }

    # Default local behavior (100% backward compatible)
    if not raw:
        target_path = Path.home().resolve()
    else:
        target_path = Path(os.path.expandvars(os.path.expanduser(raw))).resolve()
        if not target_path.is_dir():
            raise HTTPException(status_code=404, detail="not a directory: %s" % raw)

    if target_path.parent == target_path:  # filesystem root (e.g. C:\ on Windows)
        return {"path": str(target_path), "parent": None, "entries": _drives()}

    entries = _sorted_entries(target_path)
    return {"path": str(target_path), "parent": str(target_path.parent), "entries": entries}

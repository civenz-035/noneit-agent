"""Same-origin file preview for local and SSH session workspaces.

GET /api/preview/session/{session_id}/file/{file_path:path} serves a file from
the workspace backend bound to the session (local folder or SSH node) so HTML
previews and their relative assets load from the app's own origin. Same-origin
documents can be inspected by PARInspector.
"""
import posixpath
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.api.routes.workspace_shared import resolve_session_backend
from app.security import Role, require_auth
from app.workspace import assert_not_sensitive, get_shared_ssh_pool
from app.workspace.preview_projects import load_static_file_backend

router = APIRouter()

_SESSION_PREFIX = "/api/preview/session/"


def _normalize_rel(raw: str) -> str:
    cleaned = (raw or "").strip().replace("\\", "/").lstrip("/")
    norm = posixpath.normpath(cleaned) if cleaned else ""
    if not norm or norm in (".", "..") or norm.startswith("../") or "\x00" in norm:
        raise ValueError("path must stay inside the workspace")
    return norm


@router.get(
    "/preview/session/{session_id}/file/{file_path:path}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def serve_session_preview_file(
    session_id: str,
    file_path: str,
    target: Optional[str] = Query(None),
):
    try:
        backend, _target, _is_default = resolve_session_backend(
            session_id=session_id, target_spec=target, pool=get_shared_ssh_pool()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        rel = _normalize_rel(file_path)
        assert_not_sensitive(rel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    prefix_base = f"{_SESSION_PREFIX}{session_id}/file/"
    try:
        content, media_type = await load_static_file_backend(backend, rel, prefix_base)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"not a file: {rel}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Unable to read workspace file: {exc}")

    if isinstance(content, str):
        base = str(media_type).split(";")[0].strip()
        media_type = f"{base}; charset=utf-8"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )

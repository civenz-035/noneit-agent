"""REST endpoints for IDE-grade file operations (create, move, copy, delete).

All endpoints work identically on Local and SSH workspace backends.
Each mutation requires ADMIN role and enforces security checks.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.routes.workspace_shared import resolve_session_backend
from app.security import Role, require_auth
from app.workspace import get_shared_ssh_pool
from app.workspace.file_ops import (
    FileOpError,
    copy_entry,
    create_entry,
    delete_entry,
    move_entry,
)

router = APIRouter()


# -------------------- Request models --------------------


class CreateRequest(BaseModel):
    path: str
    kind: str  # "file" or "dir"
    session_id: Optional[str] = None
    target: Optional[str] = None


class MoveRequest(BaseModel):
    src: str
    dst: str
    session_id: Optional[str] = None
    target: Optional[str] = None


class CopyRequest(BaseModel):
    src: str
    dst: str
    session_id: Optional[str] = None
    target: Optional[str] = None


class DeleteRequest(BaseModel):
    path: str
    recursive: bool = False
    session_id: Optional[str] = None
    target: Optional[str] = None


# -------------------- Helpers --------------------


def _resolve_backend(
    session_id: Optional[str],
    target: Optional[str],
):
    """Resolve workspace backend, raising HTTPException on error."""
    try:
        return resolve_session_backend(
            session_id=session_id,
            target_spec=target,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _handle_fileop_error(exc: FileOpError) -> HTTPException:
    """Convert FileOpError to HTTPException with proper status."""
    return HTTPException(status_code=exc.status, detail=str(exc))


def _handle_ssh_error(exc: Exception, operation: str, target_uri: str) -> HTTPException:
    """Format SSH/backend errors for HTTP response."""
    return HTTPException(
        status_code=502,
        detail=f"Failed to {operation} on '{target_uri}': {exc}",
    )


# -------------------- Endpoints --------------------


@router.post("/agent/workspace/ops/create", dependencies=[Depends(require_auth(Role.ADMIN))])
async def ops_create(request: CreateRequest) -> Dict[str, Any]:
    """Create a new file or directory."""
    if request.kind not in ("file", "dir"):
        raise HTTPException(status_code=400, detail="kind must be 'file' or 'dir'")

    backend, target_obj, _ = _resolve_backend(request.session_id, request.target)

    try:
        result = await create_entry(backend, request.path, request.kind)
        return result
    except FileOpError as exc:
        raise _handle_fileop_error(exc) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if backend.kind == "ssh":
            raise _handle_ssh_error(exc, "create", target_obj.display_uri) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/agent/workspace/ops/move", dependencies=[Depends(require_auth(Role.ADMIN))])
async def ops_move(request: MoveRequest) -> Dict[str, Any]:
    """Move or rename a file or directory."""
    backend, target_obj, _ = _resolve_backend(request.session_id, request.target)

    try:
        result = await move_entry(backend, request.src, request.dst)
        return result
    except FileOpError as exc:
        raise _handle_fileop_error(exc) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if backend.kind == "ssh":
            raise _handle_ssh_error(exc, "move", target_obj.display_uri) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/agent/workspace/ops/copy", dependencies=[Depends(require_auth(Role.ADMIN))])
async def ops_copy(request: CopyRequest) -> Dict[str, Any]:
    """Copy a file or directory."""
    backend, target_obj, _ = _resolve_backend(request.session_id, request.target)

    try:
        result = await copy_entry(backend, request.src, request.dst)
        return result
    except FileOpError as exc:
        raise _handle_fileop_error(exc) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if backend.kind == "ssh":
            raise _handle_ssh_error(exc, "copy", target_obj.display_uri) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/agent/workspace/ops/delete", dependencies=[Depends(require_auth(Role.ADMIN))])
async def ops_delete(request: DeleteRequest) -> Dict[str, Any]:
    """Delete a file or directory."""
    backend, target_obj, _ = _resolve_backend(request.session_id, request.target)

    try:
        result = await delete_entry(backend, request.path, recursive=request.recursive)
        return result
    except FileOpError as exc:
        raise _handle_fileop_error(exc) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if backend.kind == "ssh":
            raise _handle_ssh_error(exc, "delete", target_obj.display_uri) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc


__all__ = ["router"]

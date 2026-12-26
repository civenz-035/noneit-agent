"""Preview project listing and selection (workspace-scoped).

The Preview tab follows the active session workspace and remembers which
project folder inside that workspace should be previewed. Selection is stored
in ``data/preview_projects.json`` keyed by the resolved workspace root; it
never rewrites the global ``WORKSPACE_ROOT`` setting.
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.routes.workspace_shared import resolve_session_backend
from app.security import Role, require_auth
from app.workspace import get_shared_ssh_pool
from app.workspace.preview_projects import (
    backend_app_root,
    backend_workspace_key,
    discover_over_backend,
    list_preview_projects,
    list_preview_projects_backend,
    load_static_file_backend,
    normalize_project,
    normalize_project_backend,
    project_directory,
)

router = APIRouter()
PROJECTS_STORE = Path("data/preview_projects.json")


class ProjectSelectRequest(BaseModel):
    project: str = "."


def _load_store() -> Dict[str, str]:
    try:
        data = json.loads(PROJECTS_STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}


def _save_store(data: Dict[str, str]) -> None:
    PROJECTS_STORE.parent.mkdir(parents=True, exist_ok=True)
    PROJECTS_STORE.write_text(
        json.dumps(data, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def resolve_workspace_root(
    session_id: Optional[str] = None,
    target: Optional[str] = None,
) -> Path:
    """Resolve the active workspace root (session-bound first, local only)."""
    try:
        backend, _target, _is_default = resolve_session_backend(
            session_id=session_id,
            target_spec=target,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if backend.kind != "local":
        raise HTTPException(
            status_code=400,
            detail="Preview only supports local workspaces; choose a local folder for this session.",
        )
    root = Path(backend.root_path).resolve()
    if not root.is_dir():
        raise HTTPException(status_code=400, detail=f"workspace folder not found: {root}")
    return root


def save_project_selection(root: Path, project: str) -> str:
    """Persist an explicit preview project for *root* and return its rel path."""
    root = root.resolve()
    rel = normalize_project(root, project)
    data = _load_store()
    data[str(root)] = rel
    _save_store(data)
    return rel


def stored_project(root: Path) -> Optional[str]:
    """Return the persisted project for *root* if it still exists."""
    root = root.resolve()
    rel = _load_store().get(str(root))
    if not rel:
        return None
    try:
        return normalize_project(root, rel)
    except ValueError:
        return None


def _auto_project(root: Path, projects: List[Dict[str, Any]]) -> str:
    root_entry = projects[0] if projects else None
    if root_entry and root_entry.get("has_app"):
        return "."
    apps = [p for p in projects if p.get("has_app")]
    if len(apps) == 1:
        return str(apps[0]["path"])
    return "."


def resolve_selected_project(root: Path) -> Tuple[str, bool]:
    """Return ``(project_rel, explicit)`` with auto fallback when unset."""
    projects = list_preview_projects(root)
    stored = stored_project(root)
    if stored is not None:
        return stored, True
    return _auto_project(root, projects), False


def project_payload(root: Path) -> Dict[str, Any]:
    root = root.resolve()
    projects = list_preview_projects(root)
    stored = stored_project(root)
    if stored is not None:
        selected, explicit = stored, True
    else:
        selected, explicit = _auto_project(root, projects), False
    app_root = project_directory(root, selected)
    return {
        "workspace_root": str(root),
        "app_root": str(app_root),
        "selected": selected,
        "explicit": explicit,
        "projects": projects,
    }


async def resolve_preview_backend(
    session_id: Optional[str] = None,
    target: Optional[str] = None,
) -> Any:
    """Resolve the active session workspace backend (local or SSH)."""
    try:
        backend, _target, _is_default = resolve_session_backend(
            session_id=session_id,
            target_spec=target,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if backend.kind == "local":
        root = Path(backend.root_path).resolve()
        if not root.is_dir():
            raise HTTPException(
                status_code=400, detail=f"workspace folder not found: {root}"
            )
        return backend
    try:
        if not await backend.is_dir("."):
            raise HTTPException(
                status_code=400,
                detail=f"workspace folder not found: {backend.display_uri}",
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach workspace '{backend.display_uri}': {exc}",
        )
    return backend


async def stored_project_backend(backend: Any) -> Optional[str]:
    key = backend_workspace_key(backend)
    rel = _load_store().get(key)
    if not rel:
        return None
    try:
        if backend.kind == "local":
            return normalize_project(Path(backend.root_path).resolve(), rel)
        return await normalize_project_backend(backend, rel)
    except ValueError:
        return None


async def list_projects_for_backend(backend: Any) -> List[Dict[str, Any]]:
    if backend.kind == "local":
        return list_preview_projects(Path(backend.root_path).resolve())
    return await list_preview_projects_backend(backend)


async def project_payload_backend(backend: Any) -> Dict[str, Any]:
    projects = await list_projects_for_backend(backend)
    stored = await stored_project_backend(backend)
    if stored is not None:
        selected, explicit = stored, True
    else:
        selected, explicit = _auto_project(Path(backend.root_path), projects), False
    key = backend_workspace_key(backend)
    if backend.kind == "local":
        app_root = str(project_directory(Path(backend.root_path).resolve(), selected))
    else:
        app_root = backend_app_root(backend, selected)
    return {
        "workspace_root": key,
        "app_root": app_root,
        "selected": selected,
        "explicit": explicit,
        "projects": projects,
    }


async def backend_from_key(key: str) -> Any:
    """Rebuild a workspace backend from a preview token key."""
    if key.startswith("ssh://"):
        try:
            backend, _target, _is_default = resolve_session_backend(
                target_spec=key,
                pool=get_shared_ssh_pool(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return backend
    from app.workspace import LocalWorkspaceBackend

    return LocalWorkspaceBackend(Path(key))


async def resolve_selected_project_backend(backend: Any) -> Tuple[str, bool]:
    """Return ``(project_rel, explicit)`` for any workspace backend."""
    projects = await list_projects_for_backend(backend)
    stored = await stored_project_backend(backend)
    if stored is not None:
        return stored, True
    return _auto_project(Path(backend.root_path), projects), False


@router.get(
    "/agent/workspace/preview/projects",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def list_preview_projects_route(
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """List previewable projects inside the active workspace."""
    backend = await resolve_preview_backend(session_id, target)
    return await project_payload_backend(backend)


@router.post(
    "/agent/workspace/preview/projects/select",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def select_preview_project(
    request: ProjectSelectRequest,
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Persist the project folder the Preview tab should display."""
    backend = await resolve_preview_backend(session_id, target)
    try:
        if backend.kind == "local":
            root = Path(backend.root_path).resolve()
            rel = save_project_selection(root, request.project)
        else:
            rel = await normalize_project_backend(backend, request.project)
            data = _load_store()
            data[backend_workspace_key(backend)] = rel
            _save_store(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # A manual project change cancels an agent-pushed preview override.
    from app.api.routes import workspace_preview

    workspace_preview.clear_preview_override(backend_workspace_key(backend))
    workspace_preview.clear_preview_override(backend_app_root(backend, rel))
    return await project_payload_backend(backend)

"""Node Mesh discovery and quick-bookmark APIs for the Workspace Folder Picker."""
import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.routes.workspace_shared import resolve_session_backend
from app.security import Role, require_auth
from app.workspace import NodeDescriptor, NodeMeshResolver, get_shared_ssh_pool

router = APIRouter()

_PROBE_TIMEOUT_SEC = 1.5


async def _tcp_probe(host: str, port: int, timeout: float = _PROBE_TIMEOUT_SEC) -> bool:
    """Fast non-blocking TCP reachability check."""
    if not host:
        return False
    try:
        _reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, int(port or 22)),
            timeout=timeout,
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


def _serialize_node(
    desc: NodeDescriptor,
    *,
    is_self: bool,
    reachable: Optional[bool] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": desc.node_id,
        "host": desc.target_host,
        "port": desc.port,
        "user": desc.user,
        "platform": desc.platform,
        "role": desc.role,
        "is_self": is_self,
        "aliases": list(desc.aliases),
        "source": desc.source,
        "editable": desc.source == "manual",
    }
    # Include dynamic fields for manual nodes
    if desc.source == "manual":
        if desc.key:
            item["key"] = desc.key
        if desc.bookmarks:
            item["bookmarks"] = [{"label": l, "path": p} for l, p in desc.bookmarks]
    if reachable is not None:
        item["reachable"] = reachable
    return item


@router.get("/agent/workspace/nodes", dependencies=[Depends(require_auth(Role.READER))])
async def list_workspace_nodes(probe: bool = Query(False)) -> Dict[str, Any]:
    """List ``local`` machine first plus all discovered Node Mesh targets."""
    resolver = NodeMeshResolver()
    discovered = resolver.list_nodes()

    local_entry: Dict[str, Any] = {
        "id": "local",
        "host": "localhost",
        "port": 0,
        "user": "",
        "platform": None,
        "role": "this-machine",
        "is_self": True,
        "aliases": [resolver.self_id],
    }
    if probe:
        local_entry["reachable"] = True

    nodes: List[Dict[str, Any]] = [local_entry]
    if not discovered:
        return {"nodes": nodes}

    if probe:
        probe_tasks = []
        for desc in discovered:
            if resolver.is_self(desc):
                probe_tasks.append(asyncio.sleep(0, result=True))
            else:
                probe_tasks.append(_tcp_probe(desc.target_host, desc.port))
        results = await asyncio.gather(*probe_tasks, return_exceptions=True)
        remote_items: List[Dict[str, Any]] = []
        for desc, res in zip(discovered, results):
            ok = bool(res) if not isinstance(res, BaseException) else False
            remote_items.append(
                _serialize_node(desc, is_self=resolver.is_self(desc), reachable=ok)
            )
        remote_items.sort(
            key=lambda item: (0 if item.get("reachable") else 1, str(item.get("id", "")).lower())
        )
        nodes.extend(remote_items)
    else:
        remote_items = [
            _serialize_node(desc, is_self=resolver.is_self(desc))
            for desc in discovered
        ]
        remote_items.sort(key=lambda item: str(item.get("id", "")).lower())
        nodes.extend(remote_items)

    return {"nodes": nodes}


@router.get(
    "/agent/workspace/bookmarks",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def list_workspace_bookmarks(
    target: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Return verified one-click folder bookmarks for a local or SSH node."""
    effective_target = target
    default_root: Optional[str] = None
    if effective_target:
        cleaned = effective_target.strip()
        if cleaned.lower() == "local":
            default_root = str(Path.home().resolve())
        elif cleaned.lower().startswith("ssh:"):
            default_root = "~"

    try:
        backend, target_obj, is_default = resolve_session_backend(
            session_id=session_id,
            target_spec=effective_target,
            root_override=default_root,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        bookmarks = await backend.list_bookmarks()
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach workspace '{target_obj.display_uri}': {exc}",
        )

    home_dir = backend.root_path
    if bookmarks:
        for bm in bookmarks:
            if bm.label.lower() == "home":
                home_dir = bm.path
                break

    return {
        "target": target_obj.display_uri,
        "kind": backend.kind,
        "node": backend.node_id,
        "home_dir": home_dir,
        "root": backend.root_path,
        "is_default": is_default,
        "bookmarks": [{"label": bm.label, "path": bm.path} for bm in bookmarks],
    }

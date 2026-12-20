"""Admin endpoints for manual SSH/self-hosted node management.

All endpoints require ADMIN role. Supports full CRUD + connection testing.
"""
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.security import Role, require_auth
from app.workspace import get_shared_ssh_pool
from app.workspace.manual_nodes import ManualNodeError, ManualNodeStore
from app.workspace.node_mesh import NodeDescriptor, NodeMeshResolver
from app.workspace.pool import SSHWorkspaceError

router = APIRouter()


# Shared store instance (lazily initialized on first use)
_store: Optional[ManualNodeStore] = None


def _get_store() -> ManualNodeStore:
    """Get or create the shared ManualNodeStore instance."""
    global _store
    if _store is None:
        _store = ManualNodeStore()
    return _store


def _invalidate_pool_if_needed(node_id: str, host: str, port: int, user: str) -> None:
    """Invalidate pooled connection for a node to force reconnection with new params."""
    pool = get_shared_ssh_pool()
    # Create a minimal descriptor to generate the key
    desc = NodeDescriptor(node_id=node_id, host=host, port=port, user=user, source="manual")
    try:
        # Use invalidate if available, otherwise connections will be refreshed on next use
        import asyncio
        if hasattr(pool, 'invalidate'):
            # Fire and forget (best effort)
            try:
                asyncio.get_event_loop().create_task(pool.invalidate(desc))
            except RuntimeError:
                pass  # No event loop running
    except Exception:
        pass  # Best effort


def _list_ssh_pub_keys() -> List[Dict[str, str]]:
    """List .pub files in ~/.ssh/ directory."""
    ssh_dir = Path.home() / ".ssh"
    if not ssh_dir.is_dir():
        return []
    
    keys = []
    for f in sorted(ssh_dir.iterdir()):
        if f.is_file() and f.suffix == ".pub":
            try:
                content = f.read_text(encoding="utf-8").strip()
                keys.append({"name": f.name, "key": content})
            except (OSError, UnicodeDecodeError):
                continue
    return keys


@router.post("/agent/workspace/nodes", dependencies=[Depends(require_auth(Role.ADMIN))])
async def create_or_update_manual_node(
    node: Dict[str, Any],
) -> Dict[str, Any]:
    """Create or replace a manual SSH node. Requires ADMIN role."""
    store = _get_store()
    
    try:
        result = store.upsert(node)
        # Invalidate pool to force reconnection with new params
        _invalidate_pool_if_needed(
            result["node_id"],
            result.get("host", ""),
            result.get("port", 22),
            result.get("user", ""),
        )
        return {"ok": True, "node": result}
    except ManualNodeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/agent/workspace/nodes/{node_id}",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def update_manual_node(
    node_id: str,
    updates: Dict[str, Any],
) -> Dict[str, Any]:
    """Update fields of an existing manual node. Returns 404 if not found."""
    store = _get_store()
    
    # Check if exists
    existing = store.get(node_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
    
    try:
        result = store.update(node_id, updates)
        if result is None:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
        
        # Invalidate pool
        _invalidate_pool_if_needed(
            result["node_id"],
            result.get("host", ""),
            result.get("port", 22),
            result.get("user", ""),
        )
        return {"ok": True, "node": result}
    except ManualNodeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/agent/workspace/nodes/{node_id}",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def delete_manual_node(node_id: str) -> Dict[str, Any]:
    """Delete a manual node. Returns 404 if not found."""
    store = _get_store()
    
    # Check if exists
    existing = store.get(node_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
    
    # Invalidate pool before deleting
    _invalidate_pool_if_needed(
        node_id,
        existing.get("host", ""),
        existing.get("port", 22),
        existing.get("user", ""),
    )
    
    deleted = store.delete(node_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
    
    return {"ok": True, "deleted": node_id}


@router.post(
    "/agent/workspace/nodes/test",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def test_manual_node_connection(params: Dict[str, Any]) -> Dict[str, Any]:
    """Test SSH connection parameters without saving. Returns success/failure details.
    
    Success response: {"ok": true, "reachable": true, "platform": "posix", "home_dir": "/home/user"}
    Failure response: {"ok": false, "reachable": false, "stage": "connect|auth|sftp", "detail": "..."}
    Both return HTTP 200; check ok/reachable in the JSON.
    """
    host = params.get("host", "").strip()
    if not host:
        return {"ok": False, "reachable": False, "stage": "connect", "detail": "host is required"}
    
    port_raw = params.get("port", 22)
    try:
        port = int(port_raw) if port_raw is not None else 22
        if not (1 <= port <= 65535):
            raise ValueError()
    except (ValueError, TypeError):
        return {"ok": False, "reachable": False, "stage": "connect", "detail": "port must be 1-65535"}
    
    user = params.get("user", "").strip() if params.get("user") else ""
    key = params.get("key", "").strip() if params.get("key") else ""
    platform_hint = params.get("platform", "").strip().lower() if params.get("platform") else ""
    
    # Build descriptor for test
    test_node_id = params.get("node_id", "_test_").strip() or "_test_"
    desc = NodeDescriptor(
        node_id=test_node_id,
        host=host,
        port=port,
        user=user,
        key=key,
        platform=platform_hint if platform_hint in ("posix", "windows", "android") else None,
        source="manual",
    )
    
    pool = get_shared_ssh_pool()
    
    try:
        conn, caps = await pool.get(desc)
        return {
            "ok": True,
            "reachable": True,
            "platform": caps.platform_kind,
            "home_dir": caps.home_dir,
        }
    except SSHWorkspaceError as e:
        return {
            "ok": False,
            "reachable": False,
            "stage": e.stage,
            "detail": e.message,
        }
    except Exception as e:
        return {
            "ok": False,
            "reachable": False,
            "stage": "connect",
            "detail": f"Unexpected error: {type(e).__name__}",
        }


@router.get(
    "/agent/workspace/nodes/public-keys",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def list_public_keys() -> Dict[str, Any]:
    """List SSH public keys (.pub files) from ~/.ssh/."""
    keys = _list_ssh_pub_keys()
    return {"ok": True, "keys": keys}


__all__ = ["router"]

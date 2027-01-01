"""Session, long-term memory, trace, and cost routes."""
from typing import Any, Dict, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.routes.agent_shared import MemoryCreateRequest, _recall, facade
from app.api.routes.workspace_shared import (
    resolve_session_backend,
    workspace_payload,
)
from app.config import get_settings
from app.memory import MemoryType, SQLiteMemoryStore
from app.observability.cost import CostLedger, load_prices
from app.security import Role, require_auth
from app.workspace import (
    NodeMeshResolver,
    WorkspaceTarget,
    assert_not_sensitive,
    create_workspace_backend,
    get_shared_ssh_pool,
)

router = APIRouter()


class SessionWorkspaceRequest(BaseModel):
    kind: Literal["local", "ssh"]
    root: str
    node: Optional[str] = None
    verify: bool = True


@router.get("/agent/sessions", dependencies=[Depends(require_auth(Role.READER))])
async def list_sessions() -> Dict[str, Any]:
    """List persisted conversation sessions."""
    store = facade().SQLiteSessionStore()
    return {"sessions": store.list_sessions()}


@router.get("/agent/sessions/{session_id}", dependencies=[Depends(require_auth(Role.READER))])
async def get_session_history(session_id: str) -> Dict[str, Any]:
    """Retrieve message history and optional workspace binding for a session_id."""
    store = facade().SQLiteSessionStore()
    return {
        "session_id": session_id,
        "messages": store.get_history(session_id),
        "workspace": store.get_session_workspace(session_id),
    }


@router.get(
    "/agent/sessions/{session_id}/workspace",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def get_session_workspace(session_id: str) -> Dict[str, Any]:
    """Return the session's bound workspace plus its effective resolved target."""
    store = facade().SQLiteSessionStore()
    bound = store.get_session_workspace(session_id)
    try:
        backend, target, is_default = resolve_session_backend(
            session_id=session_id,
            session_store=store,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "session_id": session_id,
        "workspace": bound,
        "effective": workspace_payload(target, is_default=is_default, backend=backend),
    }


@router.put(
    "/agent/sessions/{session_id}/workspace",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def set_session_workspace(
    session_id: str,
    request: SessionWorkspaceRequest,
) -> Dict[str, Any]:
    """Bind a local or remote SSH folder to a session (works before first message)."""
    root = (request.root or "").strip()
    if not root:
        raise HTTPException(status_code=400, detail="Workspace folder path is required.")
    try:
        assert_not_sensitive(root)
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    node = (request.node or "").strip() or None
    if request.kind == "ssh":
        if not node:
            raise HTTPException(
                status_code=400,
                detail="Remote SSH workspace requires selecting a host/node.",
            )
    else:
        node = None

    target = WorkspaceTarget(kind=request.kind, root=root, node=node)
    resolver = NodeMeshResolver()
    try:
        backend = create_workspace_backend(
            target,
            resolver=resolver,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if request.verify:
        try:
            ok = await backend.is_dir(".")
        except Exception as exc:
            status = 502 if target.kind == "ssh" else 400
            raise HTTPException(
                status_code=status,
                detail=f"Cannot connect to folder '{target.display_uri}': {exc}",
            )
        if not ok:
            raise HTTPException(
                status_code=400,
                detail=f"Folder does not exist or is not a directory: {target.display_uri}",
            )

    store = facade().SQLiteSessionStore()
    store.set_session_workspace(
        session_id,
        {"kind": target.kind, "node": target.node, "root": target.root},
    )
    resolved = workspace_payload(target, is_default=False, backend=backend)
    return {
        "session_id": session_id,
        "workspace": store.get_session_workspace(session_id),
        "effective": resolved,
        **resolved,
    }


@router.delete(
    "/agent/sessions/{session_id}/workspace",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def reset_session_workspace(session_id: str) -> Dict[str, Any]:
    """Reset a session back to the global default workspace."""
    store = facade().SQLiteSessionStore()
    store.delete_session_workspace(session_id)
    backend, target, is_default = resolve_session_backend(
        session_id=session_id,
        session_store=store,
        pool=get_shared_ssh_pool(),
    )
    return {
        "session_id": session_id,
        "reset": True,
        "workspace": None,
        "effective": workspace_payload(target, is_default=is_default, backend=backend),
    }


@router.delete("/agent/sessions/{session_id}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def delete_session(session_id: str) -> Dict[str, Any]:
    """Delete a persisted session and its messages."""
    store = facade().SQLiteSessionStore()
    deleted = store.clear_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    return {"deleted": True, "session_id": session_id}


@router.get("/memory", dependencies=[Depends(require_auth(Role.READER))])
async def list_or_search_memories(
    q: Optional[str] = None,
    memory_type: Optional[MemoryType] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """List or FTS5-search persisted long-term memories."""
    store = SQLiteMemoryStore()
    if q and q.strip():
        items = await _recall(q, store, limit, memory_type)
    else:
        items = store.list_memories(memory_type=memory_type, limit=limit)
    return {
        "memories": [item.model_dump() for item in items],
        "count": len(items),
    }


@router.post("/memory", dependencies=[Depends(require_auth(Role.ADMIN))])
async def create_memory(request: MemoryCreateRequest) -> Dict[str, Any]:
    """Store a new long-term memory item."""
    store = SQLiteMemoryStore()
    item = store.add(
        content=request.content,
        memory_type=request.memory_type,
        tags=request.tags,
        source_session_id=request.source_session_id,
        importance=request.importance,
    )
    return {"memory": item.model_dump()}


@router.delete("/memory/{memory_id}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def delete_memory(memory_id: str) -> Dict[str, Any]:
    """Delete a persisted long-term memory item."""
    store = SQLiteMemoryStore()
    deleted = store.delete(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Memory '{memory_id}' not found")
    return {"deleted": True, "id": memory_id}


@router.get("/agent/traces", dependencies=[Depends(require_auth(Role.READER))])
async def list_traces(limit: int = 20) -> Dict[str, Any]:
    """List recent agent run traces."""
    trace_store = facade().SQLiteTraceStore()
    return {"traces": trace_store.list_recent(limit=limit)}


@router.get("/agent/traces/{trace_id}", dependencies=[Depends(require_auth(Role.READER))])
async def get_trace(trace_id: str) -> Dict[str, Any]:
    """Inspect a full step-by-step run trace by trace_id."""
    trace_store = facade().SQLiteTraceStore()
    trace = trace_store.get(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    return trace.model_dump()


@router.get("/agent/costs", dependencies=[Depends(require_auth(Role.READER))])
async def agent_costs(limit: int = 20, days: int = 14) -> Dict[str, Any]:
    """Today's token/cost totals, multi-day breakdown, model stats, and recent runs."""
    settings = get_settings()
    ledger = CostLedger()
    breakdown = ledger.summary(days=days)
    return {
        "today": ledger.day_totals(),
        "recent": ledger.recent(limit),
        "summary": breakdown["summary"],
        "daily": breakdown["daily"],
        "by_model": breakdown["by_model"],
        "limits": {
            "max_run_tokens": settings.max_run_tokens,
            "max_day_tokens": settings.max_day_tokens,
            "max_run_cost_usd": settings.max_run_cost_usd,
            "max_day_cost_usd": settings.max_day_cost_usd,
            "prices_configured": bool(load_prices()),
        },
    }

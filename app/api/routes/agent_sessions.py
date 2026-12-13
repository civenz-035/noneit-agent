"""Session, long-term memory, trace, and cost routes."""
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException

from app.api.routes.agent_shared import MemoryCreateRequest, _recall, facade
from app.config import get_settings
from app.memory import MemoryType, SQLiteMemoryStore
from app.observability.cost import CostLedger, load_prices
from app.security import Role, require_auth

router = APIRouter()


@router.get("/agent/sessions", dependencies=[Depends(require_auth(Role.READER))])
async def list_sessions() -> Dict[str, Any]:
    """List persisted conversation sessions."""
    store = facade().SQLiteSessionStore()
    return {"sessions": store.list_sessions()}


@router.get("/agent/sessions/{session_id}", dependencies=[Depends(require_auth(Role.READER))])
async def get_session_history(session_id: str) -> Dict[str, Any]:
    """Retrieve message history for a specific session_id."""
    store = facade().SQLiteSessionStore()
    return {
        "session_id": session_id,
        "messages": store.get_history(session_id),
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
async def agent_costs(limit: int = 20) -> Dict[str, Any]:
    """Today's token/cost totals plus the most recent runs."""
    settings = get_settings()
    ledger = CostLedger()
    return {
        "today": ledger.day_totals(),
        "recent": ledger.recent(limit),
        "limits": {
            "max_run_tokens": settings.max_run_tokens,
            "max_day_tokens": settings.max_day_tokens,
            "max_run_cost_usd": settings.max_run_cost_usd,
            "max_day_cost_usd": settings.max_day_cost_usd,
            "prices_configured": bool(load_prices()),
        },
    }

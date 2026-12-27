"""Shared multi-client session API: history snapshots, turn submit, cancel, SSE."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app.api.routes.agent_shared import AgentRunRequest
from app.core.event_broker import get_event_broker
from app.core.session_coordinator import (
    SessionBusyError,
    get_session_coordinator,
)
from app.core.shared_turn import run_approval_turn, run_prompt_turn
from app.security.auth import Role, require_auth

router = APIRouter(prefix="/shared", tags=["shared-sessions"])

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")


def _validate_session_id(session_id: str) -> str:
    if not session_id or not _SESSION_ID_RE.match(session_id):
        raise HTTPException(
            status_code=400,
            detail="session_id must be 1-128 chars of letters, digits, '.', '_', ':', '-'",
        )
    return session_id


def _state():
    from app.api.routes import agent as agent_facade

    return agent_facade


def _history(session_id: str) -> List[Dict[str, Any]]:
    store = _state().SQLiteSessionStore()
    return store.get_history(session_id)


def _origin(session_id: str) -> str:
    if ":" in session_id:
        return session_id.split(":", 1)[0]
    prefix = session_id.split("-", 1)[0]
    if "-" in session_id and prefix in {"par", "cli", "web", "voice"}:
        return prefix
    return "web"


def _preview(messages: List[Dict[str, Any]]) -> str:
    for message in messages:
        if message.get("role") == "user":
            content = str(message.get("content", "")).strip()
            if content:
                return content[:120]
    return ""


def _session_state(session_id: str) -> Dict[str, Any]:
    state = _state()
    store = state.SQLiteSessionStore()
    coordinator = get_session_coordinator()
    broker = get_event_broker()
    messages = store.get_history(session_id)
    turn = coordinator.active_turn(session_id)
    approvals = [
        item
        for item in state.SQLiteApprovalStore().list_pending()
        if item.get("session_id") == session_id
    ]
    try:
        model = store.get_session_model(session_id)
    except Exception:
        model = None
    from app.config import get_settings
    from app.core.work_modes import mode_from_approval_policy, normalize_mode
    from app.core.workers import AUTO_WORKER, normalize_worker
    try:
        stored_mode = normalize_mode(store.get_session_setting(session_id, "mode"))
    except Exception:
        stored_mode = None
    mode = stored_mode or mode_from_approval_policy(get_settings().approval_mode)
    try:
        worker = normalize_worker(store.get_session_setting(session_id, "worker")) or AUTO_WORKER
    except Exception:
        worker = AUTO_WORKER
    exists = bool(messages) or turn is not None
    if not exists and hasattr(store, "session_exists"):
        exists = store.session_exists(session_id)
    custom_title = store.get_session_title(session_id) or ""
    return {
        "session_id": session_id,
        "exists": exists,
        "title": custom_title or _preview(messages) or session_id,
        "custom_title": custom_title,
        "messages": messages,
        "model": model,
        "mode": mode,
        "worker": worker,
        "active_turn": turn.to_dict() if turn is not None else None,
        "last_event_id": broker.last_event_id(session_id),
        "pending_approvals": approvals,
    }


class SharedSessionCreateRequest(BaseModel):
    session_id: Optional[str] = None
    model: Optional[str] = None


class SharedMessageRequest(AgentRunRequest):
    client_id: Optional[str] = None
    message_id: Optional[str] = None


class SharedSessionPatchRequest(BaseModel):
    model: Optional[str] = None
    mode: Optional[str] = None
    worker: Optional[str] = None
    title: Optional[str] = None


class SharedApprovalRequest(BaseModel):
    approved: bool
    reason: Optional[str] = None
    client_id: Optional[str] = None


def _busy_detail(active: Any) -> Dict[str, Any]:
    return {
        "code": "session_busy",
        "message": "Session already has an active turn",
        "active_turn": active.to_dict(),
    }


@router.get("/status", dependencies=[Depends(require_auth(Role.READER))])
async def shared_status() -> Dict[str, Any]:
    from app.config import get_settings

    settings = get_settings()
    coordinator = get_session_coordinator()
    approvals = _state().SQLiteApprovalStore().list_pending()
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "model": settings.model_name,
        "provider": "bedrock-mantle",
        "sessions_db": str(Path(settings.sessions_db_path).resolve()),
        "active_turns": [turn.to_dict() for turn in coordinator.list_active().values()],
        "pending_approvals": len(approvals),
    }


@router.get("/approvals", dependencies=[Depends(require_auth(Role.READER))])
async def list_shared_approvals() -> Dict[str, Any]:
    """List all pending approvals across sessions (shared session API)."""
    return {"approvals": _state().SQLiteApprovalStore().list_pending()}


@router.get("/options", dependencies=[Depends(require_auth(Role.READER))])
async def shared_options() -> Dict[str, Any]:
    from app.config import get_settings
    from app.core.work_modes import (
        MODE_LABELS,
        WORK_MODES,
        mode_from_approval_policy,
    )
    from app.core.workers import AUTO_WORKER, WORKERS

    mode_details = {
        "plan": "Read and plan only; no edits or commands.",
        "brief": "Propose a short plan and wait for Start before changing files.",
        "guided": "Ask once before the first write, then continue in scope.",
        "auto": "Work without routine approvals; pause only for risky actions.",
    }
    workers = [
        {
            "id": AUTO_WORKER,
            "label": "Auto",
            "description": "Pick the best worker for each task automatically.",
            "read_only": False,
        }
    ] + [
        {
            "id": worker.name,
            "label": worker.label,
            "description": worker.description,
            "read_only": worker.read_only,
        }
        for worker in WORKERS.values()
    ]
    return {
        "modes": [
            {
                "id": mode,
                "label": MODE_LABELS.get(mode, mode.title()),
                "description": mode_details.get(mode, ""),
            }
            for mode in WORK_MODES
        ],
        "default_mode": mode_from_approval_policy(get_settings().approval_mode),
        "workers": workers,
    }


@router.get("/sessions", dependencies=[Depends(require_auth(Role.READER))])
async def list_shared_sessions() -> Dict[str, Any]:
    state = _state()
    store = state.SQLiteSessionStore()
    coordinator = get_session_coordinator()
    broker = get_event_broker()
    sessions: List[Dict[str, Any]] = []
    seen = set()
    for row in store.list_sessions():
        session_id = row["session_id"]
        seen.add(session_id)
        try:
            messages = store.get_history(session_id)
        except Exception:
            messages = []
        turn = coordinator.active_turn(session_id)
        preview = _preview(messages)
        custom_title = (row.get("custom_title") or "").strip()
        sessions.append(
            {
                "session_id": session_id,
                "title": custom_title or preview or session_id,
                "custom_title": custom_title,
                "preview": preview,
                "origin": _origin(session_id),
                "message_count": len(messages),
                "updated_at": row.get("updated_at"),
                "created_at": row.get("created_at"),
                "active": turn is not None,
                "active_turn": turn.to_dict() if turn is not None else None,
                "last_event_id": broker.last_event_id(session_id),
                "workspace": row.get("workspace"),
            }
        )
    for session_id, turn in coordinator.list_active().items():
        if session_id in seen:
            continue
        sessions.append(
            {
                "session_id": session_id,
                "title": turn.model or session_id,
                "preview": "",
                "origin": _origin(session_id),
                "message_count": 0,
                "updated_at": turn.started_at,
                "created_at": turn.started_at,
                "active": True,
                "active_turn": turn.to_dict(),
                "last_event_id": broker.last_event_id(session_id),
            }
        )
    sessions.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return {"sessions": sessions, "count": len(sessions)}


@router.post(
    "/sessions",
    status_code=201,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def create_shared_session(request: SharedSessionCreateRequest) -> Dict[str, Any]:
    session_id = request.session_id or f"par-{uuid4().hex[:12]}"
    _validate_session_id(session_id)
    state = _state()
    store = state.SQLiteSessionStore()
    store.ensure_session(session_id)
    if request.model:
        store.set_session_model(session_id, request.model)
    state_payload = _session_state(session_id)
    get_event_broker().publish_global(
        session_id, "session_created", {"session_id": session_id}
    )
    return state_payload


@router.get(
    "/sessions/{session_id}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def get_shared_session(session_id: str) -> Dict[str, Any]:
    _validate_session_id(session_id)
    return _session_state(session_id)


@router.patch(
    "/sessions/{session_id}",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def patch_shared_session(
    session_id: str, request: SharedSessionPatchRequest
) -> Dict[str, Any]:
    _validate_session_id(session_id)
    store = _state().SQLiteSessionStore()
    store.ensure_session(session_id)
    if request.model is not None:
        store.set_session_model(session_id, request.model)
    from app.core.work_modes import normalize_mode
    from app.core.workers import normalize_worker
    if request.mode is not None:
        mode = normalize_mode(request.mode)
        if mode is None:
            raise HTTPException(status_code=400, detail="invalid mode")
        store.set_session_setting(session_id, "mode", mode)
    if request.worker is not None:
        worker = normalize_worker(request.worker)
        if worker is None:
            raise HTTPException(status_code=400, detail="invalid worker")
        store.set_session_setting(session_id, "worker", worker)
    if request.title is not None:
        title = request.title.strip()
        if len(title) > 120:
            raise HTTPException(
                status_code=400, detail="title must be at most 120 characters"
            )
        store.set_session_title(session_id, title)
    state_payload = _session_state(session_id)
    get_event_broker().publish_global(
        session_id,
        "session_updated",
        {
            "session_id": session_id,
            "title": state_payload.get("title"),
            "model": state_payload.get("model"),
            "mode": state_payload.get("mode"),
            "worker": state_payload.get("worker"),
        },
    )
    return state_payload


@router.delete(
    "/sessions/{session_id}",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def delete_shared_session(session_id: str) -> Dict[str, Any]:
    _validate_session_id(session_id)
    coordinator = get_session_coordinator()
    broker = get_event_broker()
    cancelled = coordinator.cancel(session_id, reason="session_deleted")
    state = _state()
    store = state.SQLiteSessionStore()
    existed = bool(store.get_history(session_id)) or coordinator.active_turn(session_id) is not None
    try:
        if store.clear_session(session_id):
            existed = True
    except Exception:
        existed = True
    broker.close_session(session_id)
    try:
        from app.core.attachments import delete_session_attachments
        delete_session_attachments(session_id)
    except Exception:
        pass
    broker.publish_global(
        session_id, "session_deleted", {"session_id": session_id, "deleted": existed}
    )
    return {"session_id": session_id, "deleted": existed, "cancelled": cancelled}


@router.post(
    "/sessions/{session_id}/messages",
    status_code=202,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def post_shared_message(
    session_id: str, request: SharedMessageRequest
) -> JSONResponse:
    _validate_session_id(session_id)
    if not request.prompt or not request.prompt.strip():
        raise HTTPException(status_code=400, detail="prompt must not be empty")

    coordinator = get_session_coordinator()
    broker = get_event_broker()

    if request.message_id:
        for item in reversed(broker.history(session_id, 0)):
            if item.event == "user_message" and item.data.get("message_id") == request.message_id:
                return JSONResponse(
                    status_code=202,
                    content={
                        "session_id": session_id,
                        "turn_id": item.data.get("turn_id"),
                        "run_id": item.data.get("run_id"),
                        "deduplicated": True,
                    },
                )

    run_data = (
        request.model_dump(exclude={"client_id", "message_id"})
        if hasattr(request, "model_dump")
        else request.dict(exclude={"client_id", "message_id"})
    )
    run_request = AgentRunRequest(**run_data)
    pre_events = [
        (
            "user_message",
            {
                "content": request.prompt,
                "source": "shared",
                "client_id": request.client_id,
                "message_id": request.message_id,
            },
        )
    ]

    async def _runner(turn):
        return await run_prompt_turn(turn, run_request)

    try:
        turn = await coordinator.start_turn(
            session_id=session_id,
            source="shared",
            runner=_runner,
            model=request.model,
            model_supplied=request.model is not None,
            client_id=request.client_id,
            pre_events=pre_events,
        )
    except SessionBusyError as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": _busy_detail(exc.active)},
        )

    return JSONResponse(
        status_code=202,
        content={
            "session_id": session_id,
            "turn_id": turn.turn_id,
            "run_id": turn.run_id,
        },
    )


@router.post(
    "/sessions/{session_id}/cancel",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def cancel_shared_turn(session_id: str) -> Dict[str, Any]:
    _validate_session_id(session_id)
    coordinator = get_session_coordinator()
    cancelled = coordinator.cancel(session_id)
    return {"session_id": session_id, "cancelled": cancelled}


@router.post(
    "/sessions/{session_id}/approvals/{approval_run_id}",
    status_code=202,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def resolve_shared_approval(
    session_id: str,
    approval_run_id: str,
    request: SharedApprovalRequest,
) -> JSONResponse:
    _validate_session_id(session_id)
    state = _state()
    pending = state.SQLiteApprovalStore().get(approval_run_id)
    if pending is None:
        raise HTTPException(
            status_code=404, detail=f"Pending approval '{approval_run_id}' not found"
        )
    if pending.session_id and pending.session_id != session_id:
        raise HTTPException(
            status_code=400,
            detail="Approval does not belong to this session",
        )

    coordinator = get_session_coordinator()
    pre_events = [
        (
            "approval_resolved",
            {
                "approval_run_id": approval_run_id,
                "approved": request.approved,
                "reason": request.reason,
                "client_id": request.client_id,
            },
        )
    ]

    async def _runner(turn):
        return await run_approval_turn(
            turn, approval_run_id, request.approved, request.reason
        )

    try:
        turn = await coordinator.start_turn(
            session_id=session_id,
            source="approval",
            runner=_runner,
            client_id=request.client_id,
            pre_events=pre_events,
        )
    except SessionBusyError as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": _busy_detail(exc.active)},
        )
    return JSONResponse(
        status_code=202,
        content={
            "session_id": session_id,
            "turn_id": turn.turn_id,
            "run_id": turn.run_id,
        },
    )


@router.get("/events", dependencies=[Depends(require_auth(Role.READER))])
async def stream_all_shared_events(
    request: Request,
    after: Optional[int] = Query(default=None, ge=0),
    follow: bool = Query(default=True),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    """Cross-session SSE stream for live sidebars and approval badges."""
    broker = get_event_broker()
    after_id = after
    if after_id is None and last_event_id is not None:
        try:
            after_id = max(0, int(last_event_id))
        except ValueError:
            after_id = None
    subscription = broker.subscribe_global(after_id)

    async def event_generator():
        try:
            yield "retry: 2000\n: connected\n\n"
            if subscription.resync:
                payload = json.dumps(
                    {"reason": "cursor_expired", "cursor": subscription.last_cursor},
                    ensure_ascii=False,
                )
                yield (
                    f"id: {subscription.last_cursor}\nevent: resync\n"
                    f"data: {payload}\n\n"
                )
            pending = subscription.drain_replay()
            if pending:
                for item in pending:
                    yield item.to_sse()
            if not follow:
                yield "event: end\ndata: {}\n\n"
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await subscription.next_event(timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    yield "event: end\ndata: {}\n\n"
                    break
                yield item.to_sse()
        except asyncio.CancelledError:
            raise
        finally:
            broker.unsubscribe_global(subscription)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/sessions/{session_id}/events",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def stream_shared_events(
    session_id: str,
    request: Request,
    after: Optional[int] = Query(default=None, ge=0),
    follow: bool = Query(default=True),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    _validate_session_id(session_id)
    broker = get_event_broker()
    after_id = after
    if after_id is None and last_event_id is not None:
        try:
            after_id = max(0, int(last_event_id))
        except ValueError:
            after_id = None
    if after_id is None:
        active = get_session_coordinator().active_turn(session_id)
        if active is not None and active.start_event_id > 0:
            after_id = active.start_event_id - 1
        else:
            after_id = broker.last_event_id(session_id)
    subscription = broker.subscribe(session_id, after_id)

    async def event_generator():
        try:
            yield "retry: 2000\n: connected\n\n"
            if not follow:
                for item in subscription.drain_replay():
                    yield item.to_sse()
                yield "event: end\ndata: {}\n\n"
                return
            pending = subscription.drain_replay()
            if pending:
                for item in pending:
                    yield item.to_sse()
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await subscription.next_event(timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    yield "event: end\ndata: {}\n\n"
                    break
                yield item.to_sse()
        except asyncio.CancelledError:
            raise
        finally:
            broker.unsubscribe(subscription)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

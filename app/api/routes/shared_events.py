"""Shared multi-client SSE endpoints: cross-session and per-session event streams."""
from __future__ import annotations

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.api.routes.shared_sessions import _validate_session_id
from app.core.event_broker import get_event_broker
from app.core.session_coordinator import get_session_coordinator
from app.security.auth import Role, require_auth

router = APIRouter(prefix="/shared", tags=["shared-sessions"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _parse_after(after: Optional[int], last_event_id: Optional[str]) -> Optional[int]:
    if after is not None or last_event_id is None:
        return after
    try:
        return max(0, int(last_event_id))
    except ValueError:
        return None


@router.get("/events", dependencies=[Depends(require_auth(Role.READER))])
async def stream_all_shared_events(
    request: Request,
    after: Optional[int] = Query(default=None, ge=0),
    follow: bool = Query(default=True),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    """Cross-session SSE stream for live sidebars and approval badges."""
    broker = get_event_broker()
    subscription = broker.subscribe_global(_parse_after(after, last_event_id))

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
        headers=_SSE_HEADERS,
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
    after_id = _parse_after(after, last_event_id)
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
        headers=_SSE_HEADERS,
    )

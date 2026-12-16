"""In-process per-session event broker with replay buffer for live SSE clients."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
import json
from typing import Any, Deque, Dict, List, Optional, Set

DEFAULT_BUFFER_SIZE = 500
DEFAULT_QUEUE_SIZE = 1000


@dataclass
class SessionEvent:
    """One canonical event in a session's ordered event stream."""

    event_id: int
    session_id: str
    event: str
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    turn_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "session_id": self.session_id,
            "event": self.event,
            "data": self.data,
            "timestamp": self.timestamp,
            "turn_id": self.turn_id,
        }

    def to_sse(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False)
        return f"id: {self.event_id}\nevent: {self.event}\ndata: {payload}\n\n"


class _EventQueue:
    """Minimal async queue that does not bind to an event loop at construction."""

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._items: Deque[Optional[SessionEvent]] = deque()
        self._waiters: List["asyncio.Future[None]"] = []

    def put_nowait(self, item: Optional[SessionEvent]) -> None:
        if self.maxsize > 0 and len(self._items) >= self.maxsize:
            self._items.popleft()
        self._items.append(item)
        while self._waiters:
            waiter = self._waiters.pop(0)
            if not waiter.done():
                waiter.set_result(None)

    def get_nowait(self) -> Optional[SessionEvent]:
        if not self._items:
            raise asyncio.QueueEmpty
        return self._items.popleft()

    async def get(self) -> Optional[SessionEvent]:
        while not self._items:
            loop = asyncio.get_running_loop()
            waiter = loop.create_future()
            self._waiters.append(waiter)
            try:
                await waiter
            except asyncio.CancelledError:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)
                raise
        return self.get_nowait()


class SessionSubscription:
    """A live subscriber that first receives replayed events, then queued ones."""

    def __init__(
        self,
        session_id: str,
        queue: _EventQueue,
        replay: List[SessionEvent],
        last_event_id: int,
    ) -> None:
        self.session_id = session_id
        self.queue = queue
        self.replay = replay
        self.last_event_id = last_event_id

    def drain_replay(self) -> List[SessionEvent]:
        items = self.replay
        self.replay = []
        return items

    async def next_event(self, timeout: float = 15.0) -> Optional[SessionEvent]:
        return await asyncio.wait_for(self.queue.get(), timeout=timeout)


class SessionEventBroker:
    """Fan-out + bounded replay buffer keyed by session id."""

    def __init__(
        self,
        buffer_size: int = DEFAULT_BUFFER_SIZE,
        queue_size: int = DEFAULT_QUEUE_SIZE,
    ) -> None:
        self.buffer_size = buffer_size
        self.queue_size = queue_size
        self._buffers: Dict[str, Deque[SessionEvent]] = {}
        self._seq: Dict[str, int] = {}
        self._subscribers: Dict[str, Set[_EventQueue]] = {}

    def publish(
        self,
        session_id: str,
        event: str,
        data: Optional[Dict[str, Any]] = None,
        turn_id: Optional[str] = None,
    ) -> SessionEvent:
        seq = self._seq.get(session_id, 0) + 1
        self._seq[session_id] = seq
        item = SessionEvent(
            event_id=seq,
            session_id=session_id,
            event=event,
            data=dict(data or {}),
            turn_id=turn_id,
        )
        buffer = self._buffers.get(session_id)
        if buffer is None:
            buffer = deque(maxlen=self.buffer_size)
            self._buffers[session_id] = buffer
        buffer.append(item)
        for queue in list(self._subscribers.get(session_id, ())):
            queue.put_nowait(item)
        return item

    def last_event_id(self, session_id: str) -> int:
        return self._seq.get(session_id, 0)

    def history(
        self, session_id: str, after_id: int = 0
    ) -> List[SessionEvent]:
        buffer = self._buffers.get(session_id)
        if not buffer:
            return []
        return [item for item in buffer if item.event_id > after_id]

    def subscribe(
        self, session_id: str, after_id: int = 0
    ) -> SessionSubscription:
        queue = _EventQueue(maxsize=self.queue_size)
        # Snapshot replay and register the queue in the same synchronous step so
        # no event can fall between the replay and the live stream. An id past
        # the current sequence means a stale cursor from before a restart.
        max_id = self._seq.get(session_id, 0)
        effective_after = after_id if after_id <= max_id else 0
        replay = self.history(session_id, effective_after)
        last = replay[-1].event_id if replay else self.last_event_id(session_id)
        self._subscribers.setdefault(session_id, set()).add(queue)
        return SessionSubscription(session_id, queue, replay, last)

    def unsubscribe(self, sub: SessionSubscription) -> None:
        subscribers = self._subscribers.get(sub.session_id)
        if subscribers is None:
            return
        subscribers.discard(sub.queue)
        if not subscribers:
            self._subscribers.pop(sub.session_id, None)

    def close_session(self, session_id: str) -> None:
        """Wake all subscribers and drop buffered state for a deleted session."""
        for queue in list(self._subscribers.get(session_id, ())):
            queue.put_nowait(None)
        self._subscribers.pop(session_id, None)
        self._buffers.pop(session_id, None)
        self._seq.pop(session_id, None)

    def reset(self) -> None:
        self._buffers.clear()
        self._seq.clear()
        self._subscribers.clear()


@lru_cache(maxsize=1)
def get_event_broker() -> SessionEventBroker:
    return SessionEventBroker()

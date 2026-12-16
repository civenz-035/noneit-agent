"""Authoritative per-session lock and in-flight turn coordinator."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional
from uuid import uuid4

from app.core.event_broker import SessionEventBroker, get_event_broker
from app.core.lifecycle import get_run_manager

logger = logging.getLogger(__name__)

Runner = Callable[["TurnState"], Awaitable[Optional["TurnOutcome"]]]


@dataclass
class TurnOutcome:
    """Terminal event returned by a turn runner."""

    event: str = "turn_complete"
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TurnState:
    session_id: str
    turn_id: str
    run_id: str
    source: str
    client_id: Optional[str] = None
    model: Optional[str] = None
    model_supplied: bool = False
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    start_event_id: int = 0
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: Optional[asyncio.Task] = field(default=None, repr=False)
    publish: Optional[Callable[[str, Dict[str, Any]], Any]] = field(
        default=None, repr=False
    )

    def emit(self, event: str, data: Optional[Dict[str, Any]] = None) -> Any:
        if self.publish is None:
            return None
        return self.publish(event, data or {})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "turn_id": self.turn_id,
            "run_id": self.run_id,
            "source": self.source,
            "client_id": self.client_id,
            "model": self.model,
            "started_at": self.started_at,
            "start_event_id": self.start_event_id,
        }


class SessionBusyError(Exception):
    """Raised when a session already has an active turn."""

    def __init__(self, active: TurnState) -> None:
        super().__init__(f"Session '{active.session_id}' is busy")
        self.active = active


class SessionCoordinator:
    """Owns per-session locking, turn lifecycle, and event publication."""

    def __init__(self, broker: Optional[SessionEventBroker] = None) -> None:
        self._broker = broker or get_event_broker()
        self._active: Dict[str, TurnState] = {}

    @property
    def broker(self) -> SessionEventBroker:
        return self._broker

    def active_turn(self, session_id: str) -> Optional[TurnState]:
        turn = self._active.get(session_id)
        if turn is None:
            return None
        if turn.task is not None and turn.task.done():
            self._active.pop(session_id, None)
            return None
        return turn

    def list_active(self) -> Dict[str, TurnState]:
        for session_id in list(self._active):
            self.active_turn(session_id)
        return dict(self._active)

    def emit(
        self, turn: TurnState, event: str, data: Optional[Dict[str, Any]] = None
    ) -> Any:
        payload = dict(data or {})
        payload.setdefault("turn_id", turn.turn_id)
        payload.setdefault("run_id", turn.run_id)
        payload.setdefault("session_id", turn.session_id)
        return self._broker.publish(
            turn.session_id, event, payload, turn_id=turn.turn_id
        )

    async def start_turn(
        self,
        *,
        session_id: str,
        source: str,
        runner: Runner,
        model: Optional[str] = None,
        model_supplied: bool = False,
        client_id: Optional[str] = None,
        pre_events: Optional[List[tuple]] = None,
    ) -> TurnState:
        """Reserve the session lock, publish ``turn_started``, and schedule the turn."""
        existing = self.active_turn(session_id)
        if existing is not None:
            raise SessionBusyError(existing)

        turn = TurnState(
            session_id=session_id,
            turn_id=f"turn_{uuid4().hex[:12]}",
            run_id=f"run_{uuid4().hex[:12]}",
            source=source,
            client_id=client_id,
            model=model,
            model_supplied=model_supplied,
        )
        turn.publish = lambda event, data: self.emit(turn, event, data)
        self._active[session_id] = turn

        for event_name, event_data in pre_events or []:
            published = self.emit(turn, event_name, dict(event_data or {}))
            if turn.start_event_id == 0 and published is not None:
                turn.start_event_id = published.event_id

        started_payload = {
            "turn_id": turn.turn_id,
            "run_id": turn.run_id,
            "session_id": session_id,
            "source": source,
            "client_id": client_id,
            "model": model,
            "started_at": turn.started_at,
        }
        started = self._broker.publish(
            session_id,
            "turn_started",
            started_payload,
            turn_id=turn.turn_id,
        )
        if turn.start_event_id == 0:
            turn.start_event_id = started.event_id

        async def _guarded() -> None:
            outcome: Optional[TurnOutcome] = None
            try:
                outcome = await runner(turn)
            except asyncio.CancelledError:
                turn.cancel_event.set()
                self.emit(
                    turn,
                    "turn_cancelled",
                    {
                        "turn_id": turn.turn_id,
                        "run_id": turn.run_id,
                        "reason": "cancelled",
                    },
                )
                raise
            except Exception as exc:  # pragma: no cover - defensive
                logger.exception("Shared turn %s failed", turn.turn_id)
                self.emit(
                    turn,
                    "turn_error",
                    {
                        "turn_id": turn.turn_id,
                        "run_id": turn.run_id,
                        "detail": str(exc),
                    },
                )
            else:
                if outcome is not None:
                    event = outcome.event or "turn_complete"
                    data = dict(outcome.data or {})
                    data.setdefault("turn_id", turn.turn_id)
                    data.setdefault("run_id", turn.run_id)
                    data.setdefault("session_id", session_id)
                    if event == "turn_cancelled":
                        turn.cancel_event.set()
                    self._broker.publish(
                        session_id, event, data, turn_id=turn.turn_id
                    )
            finally:
                if self._active.get(session_id) is turn:
                    self._active.pop(session_id, None)
                get_run_manager().unregister(turn.run_id)

        task = asyncio.create_task(_guarded())
        turn.task = task
        get_run_manager().register(
            run_id=turn.run_id,
            task=task,
            cancel_event=turn.cancel_event,
            session_id=session_id,
        )
        return turn

    def cancel(self, session_id: str, reason: str = "user_cancelled") -> bool:
        turn = self.active_turn(session_id)
        if turn is None:
            return False
        turn.cancel_event.set()
        get_run_manager().cancel(turn.run_id)
        return True

    async def wait(self, session_id: str, timeout: Optional[float] = None) -> None:
        turn = self.active_turn(session_id)
        if turn is None or turn.task is None:
            return
        try:
            await asyncio.wait_for(asyncio.shield(turn.task), timeout=timeout)
        except asyncio.CancelledError:
            pass
        except asyncio.TimeoutError:
            pass
        except Exception:
            pass

    async def shutdown(self) -> int:
        turns = list(self.list_active().values())
        for turn in turns:
            turn.cancel_event.set()
            if turn.task is not None and not turn.task.done():
                turn.task.cancel()
        if turns:
            await asyncio.gather(
                *(turn.task for turn in turns if turn.task is not None),
                return_exceptions=True,
            )
        self._active.clear()
        return len(turns)

    def reset(self) -> None:
        self._active.clear()


@lru_cache(maxsize=1)
def get_session_coordinator() -> SessionCoordinator:
    return SessionCoordinator()

"""Shared-session operations: create, list, status, history, send, watch."""
from __future__ import annotations

import json
import sys
import uuid
from typing import Any, Callable, Optional

from par.approvals import (
    DECISION_ALWAYS,
    DECISION_PENDING,
    DECISION_QUIT,
)
from par.client import ApiError, ParClient
from par.events import TERMINAL_EVENTS, TurnTracker, handle_event
from par.render import Renderer

EventCallback = Optional[Callable[[dict[str, Any]], None]]
ApprovalCallback = Optional[Callable[[dict[str, Any]], str]]


def generate_session_id(prefix: str = "cli") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _turn_id(response: dict[str, Any]) -> str | None:
    if not isinstance(response, dict):
        return None
    if response.get("turn_id"):
        return str(response.get("turn_id"))
    active = response.get("active_turn")
    if isinstance(active, dict) and active.get("turn_id"):
        return str(active.get("turn_id"))
    return None


def ensure_session(
    client: ParClient,
    session_id: str | None = None,
    *,
    new: bool = False,
    model: str | None = None,
) -> tuple[str, dict[str, Any], bool]:
    """Ensure a session exists; returns (session_id, snapshot, created)."""
    if new or not session_id:
        sid = session_id or generate_session_id()
        snapshot = client.create_session(sid, model=model)
        return sid, snapshot, True
    try:
        snapshot = client.get_session(session_id)
        if model:
            snapshot = client.patch_session(session_id, model=model)
        return session_id, snapshot, False
    except ApiError as exc:
        if exc.status != 404:
            raise
        snapshot = client.create_session(session_id, model=model)
        return session_id, snapshot, True


def fetch_sessions(client: ParClient) -> list[dict[str, Any]]:
    return client.list_sessions()


def show_sessions(client: ParClient, renderer: Renderer, *, json_output: bool = False) -> int:
    sessions = fetch_sessions(client)
    if json_output:
        print_json({"sessions": sessions, "count": len(sessions)})
    else:
        renderer.sessions(sessions)
    return 0


def show_status(client: ParClient, renderer: Renderer, *, json_output: bool = False) -> int:
    data = client.status()
    if json_output:
        print_json(data)
    else:
        renderer.status(data)
    return 0


def show_history(
    client: ParClient,
    session_id: str,
    renderer: Renderer,
    *,
    json_output: bool = False,
) -> int:
    snapshot = client.get_session(session_id)
    if json_output:
        print_json(snapshot)
    else:
        renderer.history(snapshot.get("messages") or [])
    return 0


def choose_resume_session(
    client: ParClient,
    renderer: Renderer,
    requested: str | None = None,
    *,
    input_fn: Callable[[str], str] = input,
    interactive: bool = False,
) -> str | None:
    if requested and str(requested).strip():
        return str(requested).strip()
    sessions = fetch_sessions(client)
    if not sessions:
        return None
    ordered = sorted(
        sessions,
        key=lambda item: (bool(item.get("active_turn")), str(item.get("updated_at") or "")),
        reverse=True,
    )
    if len(ordered) == 1 or not interactive:
        return str(ordered[0].get("session_id") or ordered[0].get("id") or "")
    renderer.line(renderer.bold("Choose a session:"))
    for index, item in enumerate(ordered, start=1):
        sid = item.get("session_id") or item.get("id") or ""
        marker = " *" if item.get("active_turn") else ""
        count = item.get("message_count")
        suffix = f" · {count} msgs" if count is not None else ""
        renderer.line(f"  {index}. {sid}{suffix}{marker}")
    while True:
        try:
            raw = input_fn("Session number [1]: ").strip()
        except (EOFError, KeyboardInterrupt):
            return str(ordered[0].get("session_id") or ordered[0].get("id") or "")
        if not raw:
            return str(ordered[0].get("session_id") or ordered[0].get("id") or "")
        if raw.isdigit() and 1 <= int(raw) <= len(ordered):
            picked = ordered[int(raw) - 1]
            return str(picked.get("session_id") or picked.get("id") or "")
        renderer.notice("Enter a number from the list.")


def _stream_once(
    client: ParClient,
    session_id: str,
    target_turn_id: str | None,
    after: int,
    renderer: Renderer,
    *,
    verbose: bool,
    show_user: bool,
    on_event: EventCallback,
) -> tuple[TurnTracker, int]:
    tracker = TurnTracker()
    cursor = after
    for envelope in client.iter_events(session_id, after=after, follow=True):
        if on_event is not None:
            on_event(envelope)
        handle_event(
            envelope,
            renderer,
            tracker,
            show_user=show_user,
            verbose=verbose,
        )
        eid = envelope.get("event_id", envelope.get("id"))
        if eid is not None:
            try:
                cursor = int(eid)
            except (TypeError, ValueError):
                pass
        event_name = str(envelope.get("event") or "")
        if event_name in TERMINAL_EVENTS:
            event_turn = str(envelope.get("turn_id") or "")
            if target_turn_id is None or not event_turn or event_turn == target_turn_id:
                break
        if tracker.saw_end:
            break
    return tracker, cursor


def _run_turn_loop(
    client: ParClient,
    session_id: str,
    target_turn_id: str | None,
    after: int,
    renderer: Renderer,
    *,
    verbose: bool,
    show_user: bool,
    on_approval: ApprovalCallback,
    on_event: EventCallback,
    auto_approve: bool,
    max_approval_rounds: int,
) -> TurnTracker:
    tracker = TurnTracker()
    current_after = after
    current_target = target_turn_id
    for _ in range(max(1, max_approval_rounds) + 1):
        tracker, current_after = _stream_once(
            client,
            session_id,
            current_target,
            current_after,
            renderer,
            verbose=verbose,
            show_user=show_user,
            on_event=on_event,
        )
        if not tracker.awaiting_approval or not tracker.approval:
            return tracker
        approval_payload = tracker.approval
        run_id = str(
            approval_payload.get("run_id")
            or approval_payload.get("approval_run_id")
            or ""
        )
        if not run_id:
            tracker.exit_code = 1
            return tracker
        if auto_approve:
            decision = DECISION_ALWAYS
        elif on_approval is not None:
            decision = on_approval(approval_payload)
        else:
            decision = DECISION_PENDING
        if decision == DECISION_PENDING:
            tracker.exit_code = 1
            return tracker
        if decision == DECISION_QUIT:
            tracker.exit_code = 1
            return tracker
        if decision == DECISION_ALWAYS:
            auto_approve = True
        approved = decision not in ("no", "reject")
        reason = None if approved else "Rejected in CLI"
        response = client.resolve_approval(
            session_id,
            run_id,
            approved,
            reason=reason,
        )
        current_target = _turn_id(response)
    tracker.exit_code = 1
    tracker.outcome = "error"
    renderer.error("Too many approval rounds; stopping.")
    return tracker


def run_prompt(
    client: ParClient,
    session_id: str,
    content: str,
    renderer: Renderer,
    *,
    model: str | None = None,
    attachment_ids: list[str] | None = None,
    verbose: bool = False,
    show_user: bool = True,
    on_approval: ApprovalCallback = None,
    on_event: EventCallback = None,
    auto_approve: bool = False,
    max_approval_rounds: int = 10,
) -> TurnTracker:
    """Submit one turn and stream it to completion, handling approvals."""
    snapshot = client.get_session(session_id)
    after = int(snapshot.get("last_event_id") or 0)
    response = client.submit_message(
        session_id,
        content,
        model=model,
        attachment_ids=attachment_ids,
        message_id=f"cli-{uuid.uuid4().hex}",
    )
    target = _turn_id(response)
    return _run_turn_loop(
        client,
        session_id,
        target,
        after,
        renderer,
        verbose=verbose,
        show_user=show_user,
        on_approval=on_approval,
        on_event=on_event,
        auto_approve=auto_approve,
        max_approval_rounds=max_approval_rounds,
    )


def watch_active_turn(
    client: ParClient,
    session_id: str,
    snapshot: dict[str, Any],
    renderer: Renderer,
    *,
    verbose: bool = False,
    on_approval: ApprovalCallback = None,
    on_event: EventCallback = None,
    auto_approve: bool = False,
) -> TurnTracker:
    active = snapshot.get("active_turn")
    if not isinstance(active, dict):
        return TurnTracker()
    turn_id = active.get("turn_id")
    start = active.get("start_event_id")
    if start is not None:
        after = max(0, int(start) - 1)
    else:
        after = int(snapshot.get("last_event_id") or 0)
    return _run_turn_loop(
        client,
        session_id,
        str(turn_id) if turn_id else None,
        after,
        renderer,
        verbose=verbose,
        show_user=True,
        on_approval=on_approval,
        on_event=on_event,
        auto_approve=auto_approve,
        max_approval_rounds=10,
    )


def resolve_and_watch(
    client: ParClient,
    session_id: str,
    run_id: str,
    approved: bool,
    renderer: Renderer,
    *,
    reason: str | None = None,
    verbose: bool = False,
    on_approval: ApprovalCallback = None,
    on_event: EventCallback = None,
    auto_approve: bool = False,
) -> TurnTracker | None:
    snapshot = client.get_session(session_id)
    after = int(snapshot.get("last_event_id") or 0)
    response = client.resolve_approval(
        session_id,
        run_id,
        approved,
        reason=reason,
    )
    target = _turn_id(response)
    if not target and not (
        response.get("accepted")
        or response.get("turn_id")
        or response.get("run_id")
    ):
        if response:
            renderer.status("Approval recorded")
        return None
    return _run_turn_loop(
        client,
        session_id,
        target,
        after,
        renderer,
        verbose=verbose,
        show_user=True,
        on_approval=on_approval,
        on_event=on_event,
        auto_approve=auto_approve,
        max_approval_rounds=10,
    )


def find_pending_approval(
    client: ParClient,
    *,
    session_id: str | None = None,
    run_id: str | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    if session_id:
        snapshot = client.get_session(session_id)
        approvals = snapshot.get("pending_approvals") or []
    else:
        status = client.status()
        approvals = status.get("pending_approvals") or []
    if run_id:
        for item in approvals:
            if not isinstance(item, dict):
                continue
            if str(item.get("run_id") or item.get("approval_run_id") or "") == str(run_id):
                sid = item.get("session_id") or session_id
                return (str(sid) if sid else None), item
        if session_id:
            return session_id, {"run_id": run_id, "session_id": session_id}
        return None, None
    for item in approvals:
        if isinstance(item, dict):
            sid = item.get("session_id") or session_id
            return (str(sid) if sid else None), item
    return session_id, None


def print_error(message: str, *, json_output: bool = False) -> None:
    if json_output:
        print(json.dumps({"error": message}, ensure_ascii=False), file=sys.stderr)
    else:
        print(f"Error: {message}", file=sys.stderr)

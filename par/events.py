"""Canonical shared-session event handling, ported from the web client."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from par.render import Renderer

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CANCELLED = 130

TERMINAL_EVENTS = {"turn_complete", "turn_cancelled", "turn_error", "session_busy"}


@dataclass
class TurnTracker:
    """Per-turn output state and final outcome."""

    event_id: int | None = None
    turn_id: str | None = None
    terminal: bool = False
    outcome: str = ""
    exit_code: int = EXIT_OK
    stop_reason: str = ""
    streamed_text: str = ""
    answer_streamed: bool = False
    awaiting_approval: bool = False
    approval: dict[str, Any] | None = None
    error: str | None = None
    saw_end: bool = False
    events: list = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)


def _elapsed_seconds(data: dict[str, Any], track: TurnTracker) -> float:
    for key in ("elapsed_ms", "duration_ms"):
        raw = data.get(key)
        if raw is not None and not isinstance(raw, bool):
            try:
                return max(0.0, float(raw) / 1000.0)
            except (TypeError, ValueError):
                pass
    for key in ("elapsed", "duration"):
        raw = data.get(key)
        if raw is not None and not isinstance(raw, bool):
            try:
                return max(0.0, float(raw))
            except (TypeError, ValueError):
                pass
    return max(0.0, time.monotonic() - track.started_at)


def _event_name(envelope: dict[str, Any]) -> str:
    return str(envelope.get("event") or envelope.get("type") or "message")


def _event_data(envelope: dict[str, Any]) -> dict[str, Any]:
    data = envelope.get("data")
    if isinstance(data, dict):
        return data
    if isinstance(data, str):
        return {"text": data}
    return {
        key: value
        for key, value in envelope.items()
        if key
        not in {
            "event",
            "event_id",
            "id",
            "session_id",
            "turn_id",
            "timestamp",
            "data",
            "type",
        }
    }


def _event_id(envelope: dict[str, Any]) -> int | None:
    raw = envelope.get("event_id", envelope.get("id"))
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _token_count(data: dict[str, Any]) -> int:
    usage = data.get("usage")
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, (int, float)):
            return int(total)
        return int(
            sum(
                value
                for value in usage.values()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            )
        )
    if isinstance(usage, (int, float)) and not isinstance(usage, bool):
        return int(usage)
    tokens = data.get("tokens")
    if isinstance(tokens, dict):
        return _token_count({"usage": tokens})
    if isinstance(tokens, (int, float)) and not isinstance(tokens, bool):
        return int(tokens)
    return 0


def _busy_message(data: dict[str, Any]) -> str:
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else data
    message = str(detail.get("message") or data.get("error") or "Session is busy")
    active = detail.get("active_turn") if isinstance(detail, dict) else None
    if isinstance(active, dict):
        tid = active.get("turn_id") or ""
        source = active.get("source") or ""
        bits = " · ".join(part for part in (tid, source) if part)
        if bits:
            message += f" ({bits})"
    return message


def handle_event(
    envelope: dict[str, Any],
    renderer: Renderer,
    tracker: TurnTracker | None = None,
    *,
    show_user: bool = True,
    verbose: bool = False,
) -> TurnTracker:
    """Render one SSE envelope and update the turn tracker."""
    track = tracker if tracker is not None else TurnTracker()
    name = _event_name(envelope)
    data = _event_data(envelope)
    eid = _event_id(envelope)
    if eid is not None:
        track.event_id = eid
    if envelope.get("turn_id"):
        track.turn_id = str(envelope.get("turn_id"))
    track.events.append(envelope)

    if name == "user_message":
        if show_user:
            content = str(data.get("content") or data.get("prompt") or "")
            if content:
                renderer.user_message(content)
    elif name in ("turn_started", "run_started"):
        if verbose:
            model = data.get("model") or envelope.get("model") or ""
            source = data.get("source") or ""
            bits = " · ".join(part for part in (source, model) if part)
            if bits:
                renderer.status(f"turn started · {bits}")
    elif name == "step_started":
        if verbose:
            step = data.get("step_number", envelope.get("step_number"))
            if step is not None:
                renderer.status(f"step {step}")
    elif name == "token":
        text = str(data.get("text") or "")
        if text:
            track.streamed_text += text
            track.answer_streamed = True
            renderer.token(text)
    elif name in ("tool_start", "tool_call"):
        renderer.tool_start(
            str(data.get("name") or "tool"),
            data.get("arguments", data.get("args")),
            step=data.get("step", data.get("step_number", envelope.get("step_number"))),
            subagent=data.get("subagent"),
        )
    elif name in ("tool_end", "tool_result"):
        is_error = data.get("is_error")
        if is_error is None and "ok" in data:
            is_error = not bool(data.get("ok"))
        output = data.get("output", "")
        error = data.get("error", "")
        if is_error and not error:
            error = output
        renderer.tool_end(
            str(data.get("name") or "tool"),
            not bool(is_error),
            output,
            error,
            verbose=verbose,
            subagent=data.get("subagent"),
        )
    elif name in ("approval_required", "awaiting_approval"):
        payload = dict(data)
        if not payload.get("run_id") and not payload.get("approval_run_id"):
            run_id = envelope.get("run_id")
            if run_id:
                payload["run_id"] = run_id
        if payload.get("current_step") is None:
            step = envelope.get("step_number", data.get("step_number"))
            if step is not None:
                payload["current_step"] = step
        track.awaiting_approval = True
        track.approval = payload
        renderer.approval_required(payload)
    elif name == "approval_resolved":
        renderer.approval_resolved(data)
    elif name == "turn_complete" or name in ("final_answer", "max_steps"):
        answer = str(data.get("answer") or "")
        if track.answer_streamed:
            renderer.finish_answer()
        elif answer:
            renderer.answer(answer)
        if name == "final_answer":
            stop_reason = "complete"
        elif name == "max_steps":
            stop_reason = "max_steps"
        else:
            stop_reason = str(data.get("stop_reason") or "")
        awaiting = bool(data.get("awaiting_approval")) or stop_reason == "awaiting_approval"
        if data.get("approval") and not track.approval:
            track.approval = data.get("approval") if isinstance(data.get("approval"), dict) else None
        if awaiting:
            track.awaiting_approval = True
        track.stop_reason = stop_reason or ("awaiting_approval" if awaiting else "complete")
        model = str(data.get("model") or envelope.get("model") or "")
        steps = data.get(
            "total_steps",
            data.get("steps", envelope.get("step_number", 0)),
        )
        tokens = _token_count(data)
        elapsed = _elapsed_seconds(data, track)
        if stop_reason not in ("command",) and model != "command":
            renderer.footer(model, steps, tokens, elapsed=elapsed)
        track.terminal = True
        track.outcome = "awaiting_approval" if awaiting else "complete"
        track.exit_code = EXIT_OK
    elif name in ("turn_cancelled", "cancelled"):
        renderer.finish_answer()
        reason = str(data.get("reason") or data.get("stop_reason") or "")
        renderer.cancelled(reason)
        track.terminal = True
        track.outcome = "cancelled"
        track.exit_code = EXIT_CANCELLED
    elif name == "timeout":
        renderer.finish_answer()
        message = str(data.get("answer") or data.get("detail") or "Timed out")
        renderer.error(message)
        track.terminal = True
        track.outcome = "timeout"
        track.error = message
        track.exit_code = EXIT_ERROR
    elif name in ("turn_error", "error"):
        message = (
            data.get("error")
            or data.get("detail")
            or data.get("message")
            or "Turn failed"
        )
        text = str(message)
        renderer.error(text)
        track.terminal = True
        track.outcome = "error"
        track.error = text
        track.exit_code = EXIT_ERROR
    elif name == "session_busy":
        message = _busy_message(data)
        renderer.error(message)
        track.terminal = True
        track.outcome = "error"
        track.error = message
        track.exit_code = EXIT_ERROR
    elif name == "notice":
        message = str(data.get("message") or "")
        if message:
            renderer.notice(message)
    elif name == "attachments":
        count = int(data.get("count") or 0)
        kinds = data.get("kinds") or []
        if count:
            suffix = f" ({', '.join(str(k) for k in kinds)})" if kinds else ""
            renderer.notice(f"{count} attachment" + ("" if count == 1 else "s") + suffix)
    elif name == "worker_selected":
        if verbose:
            worker = data.get("worker") or ""
            mode = data.get("mode") or ""
            bits = " · ".join(part for part in (str(worker), str(mode)) if part)
            if bits:
                renderer.status(f"worker {bits}")
    elif name == "end":
        track.saw_end = True
    elif verbose:
        renderer.status(f"event {name}")
    return track


process_event = handle_event

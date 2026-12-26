"""Interactive approval prompts for tool runs paused by the runtime."""
from __future__ import annotations

import sys
from typing import Any, Callable, TextIO

DECISION_APPROVE = "yes"
DECISION_REJECT = "no"
DECISION_ALWAYS = "always"
DECISION_QUIT = "quit"
DECISION_PENDING = "pending"

_VALID_DECISIONS = {
    DECISION_APPROVE,
    DECISION_REJECT,
    DECISION_ALWAYS,
    DECISION_QUIT,
    DECISION_PENDING,
}


def is_interactive(stream: TextIO | None = None) -> bool:
    target = sys.stdin if stream is None else stream
    try:
        return bool(target.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def parse_decision(raw: str) -> str | None:
    value = (raw or "").strip().lower()
    if value in ("y", "yes", "approve", "ok"):
        return DECISION_APPROVE
    if value in ("n", "no", "reject", "deny"):
        return DECISION_REJECT
    if value in ("a", "always", "all"):
        return DECISION_ALWAYS
    if value in ("q", "quit", "exit"):
        return DECISION_QUIT
    return None


def describe_pending(payload: dict[str, Any]) -> str:
    run_id = str(payload.get("run_id") or payload.get("approval_run_id") or "")
    calls = payload.get("pending_tool_calls") or []
    names = []
    for call in calls:
        if isinstance(call, dict):
            names.append(str(call.get("name") or "tool"))
    suffix = f" ({', '.join(names)})" if names else ""
    return f"run {run_id}{suffix}" if run_id else "pending tool approval"


def prompt_for_approval(
    payload: dict[str, Any],
    *,
    auto_approve: bool = False,
    interactive: bool | None = None,
    input_fn: Callable[[str], str] = input,
    output: TextIO | None = None,
    prompt_stream: TextIO | None = None,
) -> str:
    """Return yes/no/always/quit, or pending when stdin is not a terminal."""
    if auto_approve:
        return DECISION_ALWAYS
    tty = is_interactive(prompt_stream) if interactive is None else interactive
    if not tty:
        return DECISION_PENDING
    out = sys.stdout if output is None else output
    while True:
        try:
            raw = input_fn(
                "Approve tool? [y]es / [n]o / [a]lways / [q]uit: "
            )
        except (EOFError, KeyboardInterrupt):
            out.write("\n")
            out.flush()
            return DECISION_PENDING
        decision = parse_decision(raw)
        if decision is not None:
            return decision
        out.write("Please answer y, n, a or q.\n")
        out.flush()


def pending_hint(session_id: str, payload: dict[str, Any]) -> str:
    run_id = str(payload.get("run_id") or payload.get("approval_run_id") or "")
    if run_id:
        return (
            f"Approval needed for {run_id}. Run `par approve --session {session_id} {run_id}` "
            "or use an interactive terminal."
        )
    return "Approval needed. Run `par approve` or use an interactive terminal."

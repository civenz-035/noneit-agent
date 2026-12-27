"""Numbered interactive pickers for sessions and models."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from par.client import ParClient
from par.render import Renderer

CANCEL = object()


def pick_from_list(
    renderer: Renderer,
    title: str,
    items: Sequence[Any],
    render_row: Callable[[Any], str],
    *,
    input_fn: Callable[[str], str] = input,
    default: int = 1,
) -> Any:
    """Show a numbered list; returns a picked item or CANCEL on empty input.

    Non-interactive or piped callers should pass input_fn that raises EOFError
    or returns "" for every call; "" then picks the default row.
    """
    if not items:
        renderer.notice(f"No {title.lower()} to choose from.")
        return CANCEL
    renderer.line(renderer.bold(f"Choose a {title.lower()}:"))
    for index, item in enumerate(items, start=1):
        marker = " *" if index == default else "  "
        renderer.line(f"{marker}{index}. {render_row(item)}")
    while True:
        try:
            raw = input_fn(f"{title} number [{default}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            return CANCEL
        if not raw:
            return items[default - 1]
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1]
        renderer.notice("Enter a number from the list, or Enter for the default.")


def pick_session(
    client: ParClient,
    renderer: Renderer,
    sessions: Sequence[dict[str, Any]],
    *,
    input_fn: Callable[[str], str] = input,
) -> Any:
    def row(item: dict[str, Any]) -> str:
        sid = str(item.get("session_id") or item.get("id") or "")
        title = str(item.get("title") or item.get("custom_title") or "").strip()
        count = item.get("message_count")
        parts = [sid]
        if title and title != sid:
            parts.append(title)
        if count is not None:
            parts.append(f"{count} msgs")
        if item.get("active_turn"):
            parts.append("running")
        return " · ".join(parts)

    ordered = sorted(
        sessions,
        key=lambda item: (bool(item.get("active_turn")), str(item.get("updated_at") or "")),
        reverse=True,
    )
    return pick_from_list(
        renderer,
        "Session",
        ordered,
        row,
        input_fn=input_fn,
        default=1,
    )


def pick_model(
    client: ParClient,
    renderer: Renderer,
    current: str = "",
    *,
    input_fn: Callable[[str], str] = input,
) -> Any:
    try:
        models = client.list_models()
    except Exception:  # noqa: BLE001 - listing models is best-effort
        models = []
    if not models:
        return CANCEL

    def row(item: dict[str, Any]) -> str:
        name = str(item.get("id") or item.get("name") or item)
        label = str(item.get("label") or "").strip()
        suffix = " (current)" if current and name == current else ""
        return f"{name}" + (f" · {label}" if label else "") + suffix

    return pick_from_list(
        renderer,
        "Model",
        models,
        row,
        input_fn=input_fn,
        default=1,
    )

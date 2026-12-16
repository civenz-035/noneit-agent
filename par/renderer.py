"""Terminal renderer for canonical shared-session events."""
from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any, Dict, List, Optional, TextIO

ANSI = {
    "reset": "\x1b[0m",
    "dim": "\x1b[2m",
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "cyan": "\x1b[36m",
    "magenta": "\x1b[35m",
}


def _truncate(text: str, limit: int = 160) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _usage_tokens(usage: Any) -> Optional[int]:
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_tokens")
    if isinstance(total, (int, float)) and total:
        return int(total)
    total = 0
    for key in ("input_tokens", "output_tokens", "prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            total += int(value)
    return total or None


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
                elif "text" in block:
                    parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content or "")


class Renderer:
    """Thread-safe, color-aware renderer for streaming turns and history."""

    def __init__(
        self,
        stream: Optional[TextIO] = None,
        json_mode: bool = False,
        color: Optional[bool] = None,
    ) -> None:
        self.stream = stream or sys.stdout
        self.json_mode = json_mode
        self._lock = threading.Lock()
        if color is None:
            color = (
                bool(getattr(self.stream, "isatty", lambda: False)())
                and "NO_COLOR" not in os.environ
                and os.environ.get("TERM", "") != "dumb"
            )
        self.color = bool(color) and not json_mode
        self._partial_turn: Optional[str] = None
        self._saw_token = False

    # -- low level -------------------------------------------------------

    def _write(self, text: str) -> None:
        with self._lock:
            self.stream.write(text)
            self.stream.flush()

    def _style(self, text: str, style: Optional[str]) -> str:
        if not self.color or not style or style not in ANSI:
            return text
        return f"{ANSI[style]}{text}{ANSI['reset']}"

    def line(self, text: str = "", style: Optional[str] = None) -> None:
        self._write(self._style(text, style) + "\n")

    def write_prompt(self, text: str) -> None:
        self._write(text)

    # -- token line handling --------------------------------------------

    def _finish_partial(self) -> None:
        if self._partial_turn is not None:
            self._write("\n")
            self._partial_turn = None

    def render_history(self, messages: List[Dict[str, Any]]) -> None:
        if self.json_mode:
            return
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            if role == "user":
                text = _content_text(message.get("content"))
                self.line(f"you> {text}", "cyan")
            elif role == "assistant":
                text = _content_text(message.get("content"))
                if text.strip():
                    self.line(f"agent> {text}", "green")

    def render_event(
        self, envelope: Dict[str, Any], own_client_id: Optional[str] = None
    ) -> None:
        if self.json_mode:
            self._write(json.dumps(envelope, ensure_ascii=False) + "\n")
            return

        event = envelope.get("event")
        data = envelope.get("data") or {}
        if not isinstance(data, dict):
            data = {}
        turn_id = envelope.get("turn_id") or data.get("turn_id")
        run_id = data.get("run_id") or envelope.get("turn_id") or ""
        short_run = str(run_id).split("_")[-1][:8]

        if event == "user_message":
            self._finish_partial()
            content = _content_text(data.get("content"))
            if own_client_id and data.get("client_id") == own_client_id:
                self.line(f"you> {content}", "cyan")
            else:
                source = data.get("source") or "remote"
                self.line(f"[{source}] {content}", "magenta")
            return

        if event == "turn_started":
            self._finish_partial()
            self._saw_token = False
            source = data.get("source") or "shared"
            model = f" model={data.get('model')}" if data.get("model") else ""
            self.line(f"[turn {short_run}] started ({source}{model})", "dim")
            return

        if event == "token":
            text = str(data.get("text", ""))
            if not text:
                return
            if self._partial_turn != turn_id:
                self._finish_partial()
                self._write(self._style("agent> ", "green"))
                self._partial_turn = turn_id
            self._saw_token = True
            self._write(text)
            return

        if event == "tool_start":
            self._finish_partial()
            name = data.get("name") or "tool"
            args = data.get("arguments")
            args_text = ""
            if args not in (None, "", {}):
                if isinstance(args, str):
                    args_text = _truncate(args)
                else:
                    try:
                        args_text = _truncate(json.dumps(args, ensure_ascii=False))
                    except Exception:
                        args_text = _truncate(str(args))
            suffix = f" {args_text}" if args_text else ""
            self.line(f"  → tool {name} started{suffix}", "yellow")
            return

        if event == "tool_end":
            self._finish_partial()
            name = data.get("name") or "tool"
            if data.get("is_error"):
                output = _truncate(data.get("output", ""))
                suffix = f": {output}" if output else ""
                self.line(f"  ✗ tool {name} failed{suffix}", "red")
            else:
                self.line(f"  ✓ tool {name} completed", "green")
            return

        if event == "approval_required":
            self._finish_partial()
            approval_run_id = data.get("run_id") or short_run
            calls = data.get("pending_tool_calls") or []
            names = ", ".join(
                str(call.get("name", "?"))
                for call in calls
                if isinstance(call, dict)
            )
            self.line(
                f"  ! approval required [{approval_run_id}] tools: {names or 'unknown'}",
                "yellow",
            )
            self.line(
                f"    /approve {approval_run_id} [reason]   /reject {approval_run_id} [reason]",
                "dim",
            )
            return

        if event == "approval_resolved":
            self._finish_partial()
            decision = "approved" if data.get("approved") else "rejected"
            reason = data.get("reason")
            suffix = f" reason={reason}" if reason else ""
            self.line(
                f"  ! approval {decision} ({data.get('approval_run_id', short_run)}){suffix}",
                "yellow",
            )
            return

        if event == "turn_complete":
            self._finish_partial()
            answer = _content_text(data.get("answer"))
            if answer and not self._saw_token:
                self.line(f"agent> {answer}", "green")
            stop = data.get("stop_reason") or "complete"
            parts = [f"[done {short_run}]", f"stop={stop}"]
            if data.get("total_steps") is not None:
                parts.append(f"steps={data.get('total_steps')}")
            tokens = _usage_tokens(data.get("usage"))
            if tokens:
                parts.append(f"tokens={tokens}")
            if data.get("model"):
                parts.append(f"model={data.get('model')}")
            self.line(" ".join(parts), "dim")
            if stop == "awaiting_approval":
                self.line("  waiting for approval — use /approve or /reject", "dim")
            return

        if event == "turn_cancelled":
            self._finish_partial()
            self.line(f"[cancelled {short_run}]", "yellow")
            return

        if event == "turn_error":
            self._finish_partial()
            self.line(
                f"[error {short_run}] {data.get('detail', 'unknown error')}", "red"
            )
            return

        # Unknown/new events are shown compactly rather than dropped.
        self.line(f"[{event}] {_truncate(json.dumps(data, ensure_ascii=False))}", "dim")

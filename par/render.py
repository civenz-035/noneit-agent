"""Terminal rendering with optional ANSI colour and plain piped output."""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence
from typing import Any, TextIO

ANSI_RESET = "\x1b[0m"
ANSI_BOLD = "\x1b[1m"
ANSI_DIM = "\x1b[2m"
ANSI_RED = "\x1b[31m"
ANSI_GREEN = "\x1b[32m"
ANSI_YELLOW = "\x1b[33m"
ANSI_BLUE = "\x1b[34m"
ANSI_CYAN = "\x1b[36m"

_SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|password|passwd|api[_-]?key|authorization|cookie)", re.IGNORECASE
)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def should_use_plain(stream: TextIO, plain: bool | None = None) -> bool:
    if plain is not None:
        return plain
    if os.environ.get("NO_COLOR"):
        return True
    if os.environ.get("TERM", "").lower() == "dumb":
        return True
    try:
        return not stream.isatty()
    except (AttributeError, OSError, ValueError):
        return True


def _one_line(value: Any, limit: int = 120) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if _SENSITIVE_KEY_RE.search(str(key)):
                result[key] = "***"
            else:
                result[key] = _redact(item)
        return result
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def summarize_arguments(arguments: Any, limit: int = 110) -> str:
    if arguments in (None, "", {}, []):
        return ""
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except (json.JSONDecodeError, TypeError, ValueError):
            return _one_line(arguments, limit)
        return _one_line(json.dumps(_redact(parsed), ensure_ascii=False), limit)
    if isinstance(arguments, (dict, list)):
        return _one_line(json.dumps(_redact(arguments), ensure_ascii=False), limit)
    return _one_line(arguments, limit)


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content", "")
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text", "")))
            elif isinstance(part, str):
                parts.append(part)
        return "\n".join(parts)
    return str(content or "")


class Renderer:
    """Small human renderer; automatically plain when output is not a TTY."""

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        plain: bool | None = None,
        color: bool | None = None,
    ) -> None:
        self.stream: TextIO = sys.stdout if stream is None else stream
        self.plain = should_use_plain(self.stream, plain)
        if color is None:
            self.use_color = not self.plain
        else:
            self.use_color = bool(color) and not self.plain
        self._at_line_start = True
        try:
            self.width = os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            self.width = 100

    # ---------------------------------------------------------------- writes
    def _style(self, text: str, code: str) -> str:
        if not self.use_color or not text:
            return text
        return f"{code}{text}{ANSI_RESET}"

    def bold(self, text: str) -> str:
        return self._style(text, ANSI_BOLD)

    def dim(self, text: str) -> str:
        return self._style(text, ANSI_DIM)

    def cyan(self, text: str) -> str:
        return self._style(text, ANSI_CYAN)

    def green(self, text: str) -> str:
        return self._style(text, ANSI_GREEN)

    def yellow(self, text: str) -> str:
        return self._style(text, ANSI_YELLOW)

    def red(self, text: str) -> str:
        return self._style(text, ANSI_RED)

    def blue(self, text: str) -> str:
        return self._style(text, ANSI_BLUE)

    def write(self, text: str) -> None:
        if not text:
            return
        self.stream.write(text)
        self.stream.flush()
        self._at_line_start = text.endswith("\n")

    def line(self, text: str = "") -> None:
        if not self._at_line_start:
            self.write("\n")
        self.write(text + "\n")

    def blank(self) -> None:
        if not self._at_line_start:
            self.write("\n")
        self.stream.write("\n")
        self.stream.flush()
        self._at_line_start = True

    # ---------------------------------------------------------------- content
    def token(self, text: str) -> None:
        if text:
            self.write(text)

    def finish_answer(self) -> None:
        if not self._at_line_start:
            self.write("\n")

    def _inline(self, text: str) -> str:
        if self.plain:
            text = _BOLD_RE.sub(lambda m: m.group(1), text)
            return _INLINE_CODE_RE.sub(lambda m: m.group(1), text)
        text = _BOLD_RE.sub(lambda m: self.bold(m.group(1)), text)
        return _INLINE_CODE_RE.sub(lambda m: self.cyan(m.group(1)), text)

    def _markdown_line(self, line: str, in_code: bool) -> str:
        if line.strip().startswith("```"):
            return ""
        if in_code:
            return ("    " + line) if self.plain else self.dim("  " + line)
        match = _HEADING_RE.match(line)
        if match:
            title = match.group(2).strip()
            if self.plain:
                return title
            level = len(match.group(1))
            styled = self.bold(self.blue(title)) if level <= 2 else self.bold(title)
            return styled
        stripped = line.lstrip()
        if stripped.startswith("> "):
            quote = stripped[2:]
            return quote if self.plain else self.dim("│ " + quote)
        return self._inline(line)

    def render_markdown(self, text: str) -> str:
        lines: list[str] = []
        in_code = False
        for raw_line in str(text or "").splitlines():
            stripped = raw_line.strip()
            if stripped.startswith("```"):
                in_code = not in_code
                continue
            lines.append(self._markdown_line(raw_line, in_code))
        return "\n".join(lines)

    def answer(self, text: str) -> None:
        rendered = self.render_markdown(text)
        if rendered:
            self.line(rendered)

    def user_message(self, text: str) -> None:
        prefix = self.bold(self.cyan("You: "))
        content = str(text or "").strip()
        lines = content.splitlines() or [""]
        self.line(prefix + lines[0])
        for extra in lines[1:]:
            self.line("     " + extra)

    def status(self, data: Any) -> None:
        if isinstance(data, dict):
            self.runtime_status(data)
            return
        self.line(self.dim("· " + str(data)))

    def notice(self, text: str) -> None:
        self.line(self.yellow("! " + text))

    def error(self, message: str) -> None:
        self.finish_answer()
        self.line(self.red("Error: " + str(message)))

    def cancelled(self, reason: str = "") -> None:
        suffix = f" ({reason})" if reason else ""
        self.finish_answer()
        self.line(self.yellow("Cancelled" + suffix))

    # ------------------------------------------------------------------ tools
    def tool_start(
        self,
        name: str,
        arguments: Any = None,
        *,
        step: int | None = None,
        subagent: str | None = None,
    ) -> None:
        self.finish_answer()
        label = f"{subagent}:{name}" if subagent else str(name or "tool")
        summary = summarize_arguments(arguments)
        arrow = "→" if self.plain else self.cyan("→")
        body = self.bold(label) if not self.plain else label
        line = f"{arrow} {body}"
        if summary:
            line += " " + self.dim(summary)
        if step:
            line += " " + self.dim(f"· step {step}")
        self.line(line)

    def tool_end(
        self,
        name: str,
        ok: bool,
        output: Any = "",
        error: Any = "",
        *,
        verbose: bool = False,
        subagent: str | None = None,
    ) -> None:
        label = f"{subagent}:{name}" if subagent else str(name or "tool")
        if verbose and output:
            self.line(
                ("← " if self.plain else self.cyan("← "))
                + (label if self.plain else self.bold(label))
                + (f" {'ok' if ok else 'error'}")
            )
            for text_line in str(output).splitlines():
                self.line(self.dim("  " + text_line))
            return
        marker = "ok" if ok else "error"
        coloured = (self.green(marker) if ok else self.red(marker))
        summary_source = error if not ok and error else output
        summary = _one_line(summary_source, 120) if summary_source else ""
        line = (
            ("← " if self.plain else self.cyan("← "))
            + (label if self.plain else self.bold(label))
            + " "
            + coloured
        )
        if summary:
            line += " · " + self.dim(summary)
        self.line(line)

    # -------------------------------------------------------------- approvals
    def approval_required(self, payload: dict[str, Any]) -> None:
        run_id = str(payload.get("run_id") or payload.get("approval_run_id") or "")
        header = "Approval required"
        if run_id:
            header += f" · run {run_id}"
        self.line(self.yellow(header))
        step = payload.get("current_step")
        max_steps = payload.get("max_steps")
        if step is not None and max_steps:
            self.line(self.dim(f"  step {step}/{max_steps}"))
        calls = payload.get("pending_tool_calls") or []
        for call in calls:
            if not isinstance(call, dict):
                continue
            name = str(call.get("name") or "tool")
            args = call.get("arguments", call.get("args"))
            summary = summarize_arguments(args)
            line = f"  • {name}"
            if summary:
                line += f" {summary}"
            self.line(line)
        if not calls:
            self.line("  • pending tool call")

    def approval_resolved(self, payload: dict[str, Any]) -> None:
        approved = bool(payload.get("approved"))
        run_id = str(payload.get("approval_run_id") or payload.get("run_id") or "")
        reason = str(payload.get("reason") or "").strip()
        word = "approved" if approved else "rejected"
        marker = "✓" if approved else "✗"
        text = f"{marker} Approval {word}"
        if run_id:
            text += f" · run {run_id}"
        if reason:
            text += f" · {reason}"
        self.line(self.green(text) if approved else self.yellow(text))

    def pending_approvals(self, approvals: Sequence[dict[str, Any]]) -> None:
        if not approvals:
            self.line(self.dim("No pending approvals."))
            return
        for item in approvals:
            run_id = str(item.get("run_id") or item.get("approval_run_id") or "")
            session_id = str(item.get("session_id") or "")
            calls = item.get("pending_tool_calls") or []
            names = ", ".join(
                str(call.get("name") or "tool")
                for call in calls
                if isinstance(call, dict)
            )
            line = f"• {run_id or '(run)'}"
            if session_id:
                line += f" · session {session_id}"
            if names:
                line += f" · {names}"
            self.line(line)

    # ----------------------------------------------------------------- footer
    def footer(self, model: str = "", steps: Any = 0, tokens: Any = 0) -> None:
        parts: list[str] = []
        if model:
            parts.append(str(model))
        try:
            step_count = int(steps or 0)
        except (TypeError, ValueError):
            step_count = 0
        if step_count:
            parts.append(f"{step_count} step" + ("" if step_count == 1 else "s"))
        try:
            token_count = int(tokens or 0)
        except (TypeError, ValueError):
            token_count = 0
        if token_count:
            parts.append(f"{token_count} tokens")
        if parts:
            self.line(self.dim("— " + " · ".join(parts)))

    # --------------------------------------------------------------- history
    def history(self, messages: Sequence[dict[str, Any]]) -> None:
        if not messages:
            self.line(self.dim("No messages in this session yet."))
            return
        for message in messages:
            role = str(message.get("role") or "")
            text = _message_text(message).strip()
            if not text:
                continue
            if role == "user":
                self.user_message(text)
            elif role == "assistant":
                self.line(self.bold("Assistant:"))
                self.answer(text)
            else:
                self.line(self.dim(f"{role or 'message'}: {text}"))

    # --------------------------------------------------------------- objects
    def sessions(self, sessions: Sequence[dict[str, Any]]) -> None:
        if not sessions:
            self.line("No sessions yet.")
            return
        rows = []
        for item in sessions:
            session_id = str(item.get("session_id") or item.get("id") or "")
            origin = str(item.get("origin") or item.get("source") or "-")
            count = item.get("message_count")
            if count is None and isinstance(item.get("messages"), list):
                count = len(item.get("messages") or [])
            active = bool(item.get("active_turn"))
            updated = str(item.get("updated_at") or item.get("created_at") or "")
            rows.append((active, session_id, origin, count, updated))
        id_width = min(40, max(8, max(len(str(row[1])) for row in rows)))
        self.line(
            self.bold(
                f"{'':1} {'ID':<{id_width}} {'ORIGIN':<8} {'MSGS':>5} UPDATED"
            )
        )
        for active, session_id, origin, count, updated in rows:
            marker = "*" if active else " "
            display_id = session_id
            if len(display_id) > id_width:
                display_id = display_id[: id_width - 1] + "…"
            count_text = "-" if count is None else str(count)
            self.line(
                f"{marker} {display_id:<{id_width}} {origin:<8} {count_text:>5} {updated}"
            )

    def runtime_status(self, data: dict[str, Any]) -> None:
        app = data.get("app") or data.get("app_name") or data.get("service") or "par"
        env = data.get("env") or data.get("app_env") or "-"
        model = data.get("model") or "-"
        self.line(self.bold("Runtime"))
        self.line(f"  App:    {app}")
        self.line(f"  Env:    {env}")
        self.line(f"  Model:  {model}")
        active = data.get("active_turns")
        if isinstance(active, dict):
            turns: list[Any] = list(active.values())
        elif isinstance(active, list):
            turns = active
        else:
            turns = []
        self.line(f"  Active turns: {len(turns)}")
        for turn in turns:
            if isinstance(turn, dict):
                sid = turn.get("session_id") or ""
                tid = turn.get("turn_id") or ""
                source = turn.get("source") or ""
                detail = " · ".join(part for part in (sid, tid, source) if part)
                if detail:
                    self.line(self.dim("    " + detail))
        approvals = data.get("pending_approvals") or []
        self.line(f"  Pending approvals: {len(approvals)}")
        for approval in approvals:
            if isinstance(approval, dict):
                run_id = approval.get("run_id") or approval.get("approval_run_id") or ""
                sid = approval.get("session_id") or ""
                detail = " · ".join(part for part in (run_id, sid) if part)
                if detail:
                    self.line(self.dim("    " + detail))

    def help(self) -> None:
        self.line(self.bold("par commands"))
        rows = [
            ("/sessions", "List shared sessions"),
            ("/resume [id]", "Join an existing session"),
            ("/new [id]", "Create and switch to a new session"),
            ("/status", "Show runtime status"),
            ("/history", "Show session history"),
            ("/cancel", "Cancel the active turn"),
            ("/approvals", "List pending approvals"),
            ("/approve [run_id] [reason]", "Approve a pending tool call"),
            ("/reject [run_id] [reason]", "Reject a pending tool call"),
            ("/model [name]", "Show or switch the session model"),
            ("/help", "Show this help"),
            ("/exit", "Leave the CLI"),
        ]
        width = max(len(name) for name, _ in rows)
        for name, description in rows:
            self.line(f"  {name:<{width}}  {description}")
        self.line(
            self.dim(
                "  Other slash commands (/clear, /reset, /thinking, ...) are sent to the server."
            )
        )

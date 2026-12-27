"""Terminal rendering with optional ANSI colour and plain piped output."""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence
from typing import Any, TextIO

from par.markdown_tty import MarkdownTty, render_plain_markdown
from par.spinner import Spinner
from par.term_io import ClusterBuffer, display_width, pad_display, truncate_display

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


def _format_elapsed(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return ""
    if seconds < 0:
        return ""
    if seconds < 1:
        return f"{round(seconds * 1000)}ms"
    return f"{seconds:.1f}s"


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
        self._cluster = None if self.plain else ClusterBuffer()
        self._spinner = Spinner(self.stream, enabled=not self.plain)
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
        if self._spinner.active:
            self._spinner.clear_before_write()
        self.stream.write(text)
        self.stream.flush()
        self._at_line_start = text.endswith("\n")

    def line(self, text: str = "") -> None:
        if self._spinner.active:
            self._spinner.stop()
        if not self._at_line_start:
            self.write("\n")
        self.write(text + "\n")

    def blank(self) -> None:
        if self._spinner.active:
            self._spinner.stop()
        if not self._at_line_start:
            self.write("\n")
        self.stream.write("\n")
        self.stream.flush()
        self._at_line_start = True

    # ---------------------------------------------------------------- content
    def token(self, text: str) -> None:
        if not text:
            return
        if self._spinner.active:
            self._spinner.stop()
        if self._cluster is None:
            self.write(text)
            return
        ready = self._cluster.feed(text)
        if ready:
            self.write(ready)

    def finish_answer(self) -> None:
        if self._cluster is not None:
            rest = self._cluster.flush()
            if rest:
                self.write(rest)
        if not self._at_line_start:
            self.write("\n")

    def _inline(self, text: str) -> str:
        if self.plain:
            return MarkdownTty(self).plain_inline(text)
        return MarkdownTty(self).inline(text)

    def render_markdown(self, text: str) -> str:
        if self.plain:
            return render_plain_markdown(text)
        return MarkdownTty(self).render(text)

    # ------------------------------------------------------ spinner & screen
    def start_spinner(self, message: str = "thinking…") -> bool:
        return self._spinner.start(message)

    def stop_spinner(self) -> None:
        self._spinner.stop()

    def clear_screen(self) -> None:
        if self.plain:
            return
        self.write("\x1b[2J\x1b[H")

    def header(
        self,
        *,
        version: str = "",
        server: str = "",
        session_id: str = "",
        title: str = "",
        model: str = "",
        workspace: str = "",
    ) -> None:
        lines = [f"{self.bold('NoneIT CLI')} {self.cyan('v' + version)}"]
        if server:
            lines.append(self.dim("  Server     ") + server)
        if session_id:
            session = session_id + (f" · {title}" if title else "")
            lines.append(self.dim("  Session    ") + session)
        if model:
            lines.append(self.dim("  Model      ") + model)
        if workspace:
            lines.append(self.dim("  Workspace  ") + workspace)
        lines.append(
            self.dim("  /help commands · /sessions switch · @file attach · Ctrl+C cancel")
        )
        self.line("\n".join(lines))

    def workspace(self, payload: dict[str, Any]) -> None:
        kind = str(payload.get("kind") or "local")
        node = str(payload.get("node") or "")
        display = str(payload.get("display_uri") or payload.get("root") or "-")
        parts = [kind]
        if node:
            parts.append(f"node {node}")
        parts.append(display)
        if payload.get("is_default"):
            parts.append("(default)")
        line = self.bold("Workspace") + " " + " · ".join(parts)
        source = str(payload.get("source") or "")
        if source:
            line += self.dim(f" · source {source}")
        self.line(line)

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
        if self.plain:
            line = f"→ {label}"
            if summary:
                line += " " + summary
            if step:
                line += f" · step {step}"
            self.line(line)
            return
        line = f"{self.cyan('▸')} {self.bold(label)}"
        if summary:
            line += " " + self.dim(f"({summary})")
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
        marker = "ok" if ok else "error"
        coloured = self.green(marker) if ok else self.red(marker)
        if self.plain:
            arrow = "← "
            name_part = label + " "
        else:
            arrow = self.dim("  └ ") + self.bold(label) + " " + self.dim("->") + " "
            name_part = ""
        if verbose and output:
            self.line(arrow + name_part + coloured)
            for text_line in str(output).splitlines():
                self.line(self.dim("    " + text_line))
            return
        summary_source = error if not ok and error else output
        summary = _one_line(summary_source, 120) if summary_source else ""
        line = arrow + name_part + coloured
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
    def footer(
        self,
        model: str = "",
        steps: Any = 0,
        tokens: Any = 0,
        elapsed: Any = None,
    ) -> None:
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
        if not self.plain and elapsed is not None:
            elapsed_text = _format_elapsed(elapsed)
            if elapsed_text:
                parts.append(elapsed_text)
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
        id_width = min(40, max(8, max(display_width(str(row[1])) for row in rows)))
        self.line(
            self.bold(
                f"{'':1} {pad_display('ID', id_width)} {'ORIGIN':<8} {'MSGS':>5} UPDATED"
            )
        )
        for active, session_id, origin, count, updated in rows:
            marker = "*" if active else " "
            display_id = truncate_display(session_id, id_width)
            count_text = "-" if count is None else str(count)
            self.line(
                f"{marker} {pad_display(display_id, id_width)} {origin:<8} {count_text:>5} {updated}"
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

    def render_costs(self, payload: dict[str, Any]) -> None:
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        total_tokens = usage.get("total_tokens", payload.get("total_tokens", 0))
        total_cost = usage.get(
            "total_cost", payload.get("total_cost", payload.get("total", 0))
        )
        line = (
            self.bold("Costs")
            + f" · tokens {total_tokens} · cost {total_cost}"
        )
        self.line(line)
        recent = payload.get("recent") or payload.get("models") or []
        if not isinstance(recent, list) or not recent:
            self.line(self.dim("No recent usage rows."))
            return
        for row in recent[:10]:
            if not isinstance(row, dict):
                continue
            model = str(row.get("model") or row.get("name") or "-")
            tokens = row.get("tokens", row.get("total_tokens", "-"))
            cost = row.get("cost", row.get("total_cost", "-"))
            self.line(
                f"  {pad_display(model, 24)} {tokens!s:>10} {cost!s:>12}"
            )

    def help(self) -> None:
        self.line(self.bold("par commands"))
        groups = [
            (
                "Session",
                [
                    ("/sessions", "List shared sessions"),
                    ("/resume [id]", "Join an existing session"),
                    ("/new [id]", "Create and switch to a new session"),
                    ("/rename [title]", "Show or change the session title"),
                    ("/history", "Show session history"),
                ],
            ),
            (
                "Runtime",
                [
                    ("/status", "Show runtime status"),
                    ("/workspace [target]", "Show or inspect the active workspace"),
                    ("/model [name]", "Show or switch the session model"),
                    ("/cost", "Show token/cost usage summary"),
                    ("/cancel", "Cancel the active turn"),
                ],
            ),
            (
                "Approvals",
                [
                    ("/approvals", "List pending approvals"),
                    ("/approve [run_id] [reason]", "Approve a pending tool call"),
                    ("/reject [run_id] [reason]", "Reject a pending tool call"),
                ],
            ),
            (
                "Screen",
                [
                    ("/cls", "Clear the terminal screen"),
                    ("/help", "Show this help"),
                    ("/exit", "Leave the CLI"),
                ],
            ),
        ]
        width = max(
            display_width(name)
            for _, rows in groups
            for name, _ in rows
        )
        for title, rows in groups:
            self.line(self.dim(f"[{title}]"))
            for name, description in rows:
                self.line(f"  {pad_display(name, width)}  {description}")
        self.line(
            self.dim(
                "  Other slash commands (/clear, /reset, /thinking, ...) are sent to the server."
            )
        )

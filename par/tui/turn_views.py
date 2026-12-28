"""Chat turn cards for the par terminal UI: user, markdown answer, command output."""
from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Markdown, Static

from par.render_helpers import one_line
from par.stream_clean import clean_text

PREVIEW_LINES = 12


def _output_text(output: Any, error: Any = "") -> str:
    if isinstance(output, dict):
        parts = []
        for key in ("stdout", "stderr", "output"):
            value = output.get(key)
            if value:
                parts.append(str(value))
        text = "\n".join(parts)
    elif output not in (None, ""):
        text = str(output)
    else:
        text = ""
    if error and not text:
        text = str(error)
    return text


class UserTurnCard(Static):
    def __init__(self, text: str, **kwargs: Any) -> None:
        self.raw_text = text
        super().__init__(text, classes="user-turn", **kwargs)

    def render(self) -> str:
        return f"› {self.raw_text}"


class AssistantTurnBlock(Markdown):
    """Streams tokens into a Markdown widget, throttling re-renders."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__("", classes="assistant-turn", **kwargs)
        self._raw = ""
        self._render_scheduled = False

    @property
    def text_content(self) -> str:
        return self._raw

    def append_text(self, text: str) -> None:
        self._raw += clean_text(text)
        self._schedule_render()

    def finish(self, final: str | None = None) -> None:
        if final:
            cleaned = clean_text(final)
            if len(cleaned) >= len(self._raw) or not self._raw:
                self._raw = cleaned
        if not self._raw.strip():
            self._raw = "(no answer)"
        self._render_now()

    def _schedule_render(self) -> None:
        if not self._render_scheduled:
            self._render_scheduled = True
            self.call_after_refresh(self._flush_render)

    def _flush_render(self) -> None:
        self._render_scheduled = False
        self._render_now()

    def _render_now(self) -> None:
        self.update(self._raw)


class CommandOutputCard(Vertical):
    """Visible card for a shell command result with an expandable tail."""

    def __init__(self, command: str = "", **kwargs: Any) -> None:
        super().__init__(classes="command-card", **kwargs)
        self.command = command
        self.ok: bool | None = None
        self.full_output = ""
        self._show_all = False
        self._header = Static("", classes="command-head")
        self._body = Static("", classes="command-body")
        self._footer = Static("", classes="command-footer")

    def compose(self) -> ComposeResult:
        yield self._header
        yield self._body
        yield self._footer

    def on_mount(self) -> None:
        self._redraw()

    def set_result(self, ok: bool, output: Any = "", error: Any = "") -> None:
        self.ok = ok
        self.full_output = _output_text(output, error).rstrip()
        self._show_all = False
        self._redraw()

    def toggle_all(self) -> None:
        if self.line_count > PREVIEW_LINES:
            self._show_all = not self._show_all
            self._redraw()

    @property
    def line_count(self) -> int:
        return len(self.full_output.splitlines()) if self.full_output else 0

    @property
    def lines(self) -> list[str]:
        return self.full_output.splitlines()

    def _redraw(self) -> None:
        mark = "…" if self.ok is None else ("✓" if self.ok else "✗")
        head = f"$ {self.command or 'command'}" if self.command else "$ command"
        self._header.update(f"{head}  {mark}")
        lines = self.lines
        if not lines:
            self._body.update("(no output)")
            self._footer.update("")
            self._footer.display = False
        else:
            shown = lines if (self._show_all or len(lines) <= PREVIEW_LINES) else lines[:PREVIEW_LINES]
            self._body.update("\n".join(shown))
            if len(lines) > PREVIEW_LINES:
                label = "Collapse" if self._show_all else f"Show all {len(lines)} lines"
                self._footer.update(f"[▸ {label}]" if not self._show_all else f"[▾ {label}]")
                self._footer.display = True
            else:
                self._footer.display = False

    def on_click(self, event: Any) -> None:
        self.toggle_all()

    def on_key(self, event: Any) -> None:
        if event.key in ("enter", "space"):
            self.toggle_all()
            event.stop()


class CommandOutputMixin:
    """Kept for callers that want one-line summaries of command output."""

    @staticmethod
    def summary(output: Any, limit: int = 90) -> str:
        return one_line(_output_text(output), limit)

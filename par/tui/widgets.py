"""Textual widgets for the par terminal UI."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Static

from par.render_helpers import one_line, summarize_arguments
from par.term_io import truncate_display
from par.tui.autocomplete import ComposerInput, SlashAutocomplete
from par.tui.turn_views import AssistantTurnBlock, CommandOutputCard, UserTurnCard

DOT_OK = "[#3fb950]●[/]"
DOT_BAD = "[#f85149]●[/]"
DOT_IDLE = "[#8b949e]●[/]"

TOOL_CATEGORIES = {
    "shell": "commands",
    "run_command": "commands",
    "bash": "commands",
    "read_file": "reads",
    "write_file": "edits",
    "edit_file": "edits",
    "list_files": "reads",
}


class SessionSelected(Message):
    def __init__(self, session_id: str) -> None:
        super().__init__()
        self.session_id = session_id


class ApprovalDecided(Message):
    def __init__(self, approved: bool, always: bool, run_id: str = "") -> None:
        super().__init__()
        self.approved = approved
        self.always = always
        self.run_id = run_id


class SessionTabBar(Horizontal):
    """Max 5 session tabs, active tab highlighted."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._ids: list[str] = []
        self._generation = 0

    def set_sessions(self, sessions: list[dict[str, Any]], active_id: str) -> None:
        self.remove_children()
        self._ids = []
        self._generation += 1
        ordered = list(sessions or [])
        if active_id and not any(
            str(item.get("session_id") or item.get("id")) == active_id for item in ordered
        ):
            ordered.insert(0, {"session_id": active_id, "title": active_id})
        for item in ordered[:5]:
            sid = str(item.get("session_id") or item.get("id") or "")
            if not sid:
                continue
            label = str(item.get("title") or sid)
            label = truncate_display(label, 18)
            if sid == active_id:
                label = "● " + label
            button = Button(label, id=f"tab-{self._generation}-{len(self._ids)}")
            button.tooltip = sid
            if sid == active_id:
                button.add_class("active-tab")
            self._ids.append(sid)
            self.mount(button)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id and event.button.id.startswith("tab-"):
            index = int(event.button.id.rsplit("-", 1)[1])
            if 0 <= index < len(self._ids):
                self.post_message(SessionSelected(self._ids[index]))


class ToolChip(Static):
    def __init__(self, name: str, arguments: Any = None, **kwargs: Any) -> None:
        self.tool_name = name
        self.arguments = arguments
        self.ok: bool | None = None
        summary = summarize_arguments(arguments)
        line = f"▸ {name}" + (f" ({summary})" if summary else "") + " …"
        super().__init__(line, **kwargs)

    def complete(self, ok: bool, output: Any = "", error: Any = "") -> None:
        self.ok = ok
        summary = one_line(error if not ok and error else output, 90)
        mark = "✓" if ok else "✗"
        line = f"▸ {self.tool_name} — {mark}"
        if summary:
            line += f" · {summary}"
        self.update(line)


class CollapsedToolGroup(Vertical):
    """Consecutive tools rolled into one summary header; click to expand."""

    can_focus = True

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.expanded = False
        self._chips: list[ToolChip] = []
        self._header = Static("", classes="tool-group-header")
        self._details = Vertical(classes="tool-details")

    def compose(self) -> ComposeResult:
        yield self._header
        yield self._details

    def on_mount(self) -> None:
        self._refresh_header()

    def add_tool(self, name: str, arguments: Any = None) -> ToolChip:
        chip = ToolChip(name, arguments)
        self._chips.append(chip)
        if self._details.is_mounted:
            self._details.mount(chip)
        else:

            def mount_later() -> None:
                if chip.parent is None and self._details.is_mounted:
                    self._details.mount(chip)

            self.call_later(mount_later)
        self._refresh_header()
        return chip

    def complete_last(self, ok: bool, output: Any = "", error: Any = "") -> None:
        if self._chips:
            self._chips[-1].complete(ok, output, error)
        self._refresh_header()

    def counts(self) -> dict[str, int]:
        totals = {"reads": 0, "edits": 0, "commands": 0}
        for chip in self._chips:
            key = TOOL_CATEGORIES.get(chip.tool_name, "reads")
            totals[key] += 1
        return totals

    def _refresh_header(self) -> None:
        totals = self.counts()
        total = len(self._chips)
        arrow = "▾" if self.expanded else "▸"
        detail = " · ".join(f"{count} {label}" for label, count in totals.items() if count)
        self._header.update(f"{arrow} {total} tools · {detail}" if detail else f"{arrow} {total} tools")

    def toggle(self, expanded: bool | None = None) -> None:
        self.expanded = (not self.expanded) if expanded is None else bool(expanded)
        self._details.display = self.expanded
        self._refresh_header()

    def on_click(self, event: Any) -> None:
        self.toggle()

    def on_key(self, event: Any) -> None:
        if event.key in ("enter", "space"):
            self.toggle()
            event.stop()


class ApprovalPill(Static):
    """Clickable approval action with an explicit colour class."""

    def __init__(self, label: str, pill_id: str, color_class: str, **kwargs: Any) -> None:
        super().__init__(label, id=pill_id, classes=f"pill {color_class}", **kwargs)


class ApprovalBanner(Horizontal):
    """Visible approval prompt with clickable, colour-coded action pills."""

    PILLS: ClassVar[dict[str, tuple[str, str]]] = {
        "approve-yes": ("Approve · Y", "pill-yes"),
        "approve-always": ("Always · A", "pill-always"),
        "approve-no": ("Reject · N", "pill-no"),
    }

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.approval_run_id = ""
        self._label = Static("", id="approval-label")

    def compose(self) -> ComposeResult:
        yield self._label
        for pill_id, (label, color_class) in self.PILLS.items():
            yield ApprovalPill(label, pill_id, color_class)

    def show_request(self, run_id: str, description: str) -> None:
        self.approval_run_id = run_id
        self._label.update(description or f"Approve run {run_id}?")
        self.add_class("visible")

    def hide_request(self) -> None:
        self.approval_run_id = ""
        self.remove_class("visible")

    def decide(self, approved: bool, always: bool, run_id: str = "") -> None:
        target = run_id or self.approval_run_id
        self.hide_request()
        self.post_message(ApprovalDecided(approved, always, target))

    def on_click(self, event: Any) -> None:
        mapping = {
            "approve-yes": (True, False),
            "approve-always": (True, True),
            "approve-no": (False, False),
        }
        widget = getattr(event, "widget", None)
        while widget is not None and widget.id not in mapping:
            widget = widget.parent
        if widget is not None and widget.id in mapping:
            approved, always = mapping[widget.id]
            self.decide(approved, always)
            event.stop()


def shorten_path(path: str, width: int = 34) -> str:
    text = one_line(path or "", 200)
    home = os.path.expanduser("~")
    if home and home not in ("~", "/") and text.startswith(home):
        text = "~" + text[len(home):]
    if len(text) > width:
        head = width // 2 - 2
        tail = width - head - 1
        text = text[:head] + "…" + text[-tail:]
    return text


class ContextSidebar(Vertical):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.title_widget = Static("", id="sidebar-title")
        self.context_widget = Static("", id="sidebar-context")
        self.runtime_widget = Static("", id="sidebar-runtime")
        self.git_widget = Static("", id="sidebar-git")
        self.approvals_widget = Static("", id="sidebar-approvals")

    def compose(self) -> ComposeResult:
        yield self.title_widget
        yield self.context_widget
        yield self.runtime_widget
        yield self.git_widget
        yield self.approvals_widget

    @property
    def last_state(self) -> dict[str, Any]:
        return getattr(self, "_last_state", {})

    def refresh_sidebar(self, state: dict[str, Any]) -> None:
        self._last_state = state
        title = state.get("title") or state.get("session_id") or "—"
        self.title_widget.update(f"[b]Session[/]\n{one_line(title, 40)}")
        tokens = state.get("tokens", 0)
        cost = state.get("cost", "—")
        self.context_widget.update(f"[b]Context[/]\nTokens: {tokens}\nCost: {cost}")
        server_ok = state.get("server_ok", False)
        server_dot = DOT_OK if server_ok else DOT_BAD
        server_text = "Connected" if server_ok else "Error"
        workspace = state.get("workspace") or "local · —"
        model = state.get("model") or "—"
        stream_dot = (
            DOT_IDLE
            if state.get("running")
            else (DOT_OK if state.get("stream_ok", server_ok) else DOT_BAD)
        )
        self.runtime_widget.update(
            "[b]Runtime / Workspace[/]\n"
            f"{server_dot} Server: {server_text}\n"
            f"Workspace: {one_line(workspace, 30)}\n"
            f"Active Model: {model}\n"
            f"{stream_dot} SSE stream: {'live' if state.get('stream_ok', server_ok) else 'idle'}"
        )
        branch = state.get("branch") or "—"
        cwd = state.get("cwd") or "—"
        self.git_widget.update(f"[b]Path[/]\n{shorten_path(cwd)}\n[b]Branch[/]\n{one_line(branch, 24)}")
        pending = state.get("pending_approvals") or 0
        self.approvals_widget.update(f"[b]Approvals[/]\nPending: {pending}")


class StatusBar(Static):
    def update_status(self, state: dict[str, Any]) -> None:
        running = bool(state.get("running"))
        if running:
            blocks = "■" * 6 + "·" * 3
            left = f"{blocks} running · esc interrupt"
        else:
            left = "○ idle"
        steps = state.get("steps", 0)
        shells = state.get("shells", 0)
        tokens = state.get("tokens", 0)
        right = f"steps {steps} · shells {shells} · tokens {tokens} · ctrl+p commands"
        self.update(f"{left}   {right}")


class ChatView(VerticalScroll):
    def add_user(self, text: str) -> UserTurnCard:
        card = UserTurnCard(text)
        self.mount(card)
        self.scroll_end(animate=False)
        return card

    def add_assistant(self) -> AssistantTurnBlock:
        block = AssistantTurnBlock()
        self.mount(block)
        self.scroll_end(animate=False)
        return block

    def add_tool_group(self) -> CollapsedToolGroup:
        group = CollapsedToolGroup()
        self.mount(group)
        self.scroll_end(animate=False)
        return group

    def add_command_output(self, command: str = "") -> CommandOutputCard:
        card = CommandOutputCard(command)
        self.mount(card)
        self.scroll_end(animate=False)
        return card

    def add_markdown_note(self, text: str) -> AssistantTurnBlock:
        block = AssistantTurnBlock()
        self.mount(block)
        block.finish(text)
        self.scroll_end(animate=False)
        return block

    def clear_all(self) -> None:
        self.remove_children()


@dataclass
class Choice:
    value: str
    label: str


def composer_input(**kwargs: Any) -> ComposerInput:
    return ComposerInput(placeholder="Type a message, or /help for commands…", id="composer", **kwargs)


def apply_sidebar_width(app_widget: Widget, width: int) -> None:
    for screen in app_widget.screen_stack:
        screen.set_class(width < 95, "narrow")


__all__ = [
    "ApprovalBanner",
    "ApprovalDecided",
    "ApprovalPill",
    "AssistantTurnBlock",
    "ChatView",
    "Choice",
    "CollapsedToolGroup",
    "CommandOutputCard",
    "ContextSidebar",
    "SessionSelected",
    "SessionTabBar",
    "SlashAutocomplete",
    "StatusBar",
    "ToolChip",
    "UserTurnCard",
    "apply_sidebar_width",
    "composer_input",
    "shorten_path",
]

"""Slash-command autocomplete popup and composer input for the par TUI."""
from __future__ import annotations

from typing import Any, ClassVar

from textual.binding import Binding
from textual.events import Key
from textual.widgets import Input, OptionList
from textual.widgets.option_list import Option

SLASH_COMMANDS: ClassVar[list[tuple[str, str]]] = [
    ("/help", "show commands and tips"),
    ("/new", "start a new session"),
    ("/resume", "switch to another session"),
    ("/sessions", "pick another session"),
    ("/model", "switch the model"),
    ("/workspace", "inspect the workspace"),
    ("/cost", "show token usage and cost"),
    ("/approve", "approve the pending tool call"),
    ("/reject", "reject the pending tool call"),
    ("/clear", "clear the chat view"),
    ("/thinking", "toggle thinking display"),
    ("/settings", "open settings pickers"),
    ("/quit", "exit the TUI"),
]


def filter_commands(prefix: str) -> list[tuple[str, str]]:
    text = prefix.strip().lower()
    if not text.startswith("/") or " " in text:
        return []
    return [(name, desc) for name, desc in SLASH_COMMANDS if name.startswith(text)]


class SlashAutocomplete(OptionList):
    """Floating suggestion list rendered above the composer."""

    can_focus = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.visible_commands: list[str] = []

    def show_for(self, prefix: str) -> bool:
        matches = filter_commands(prefix)
        self.visible_commands = [name for name, _ in matches]
        self.clear_options()
        for name, desc in matches:
            self.add_option(Option(f"{name}  — {desc}", id=name))
        if matches:
            self.highlighted = 0
            self.add_class("visible")
            return True
        self.hide_popup()
        return False

    def hide_popup(self) -> None:
        self.remove_class("visible")
        self.visible_commands = []

    @property
    def is_open(self) -> bool:
        return self.has_class("visible")

    def move(self, delta: int) -> None:
        if self.visible_commands:
            current = self.highlighted if self.highlighted is not None else 0
            self.highlighted = (current + delta) % len(self.visible_commands)

    def highlighted_command(self) -> str:
        if not self.visible_commands:
            return ""
        index = self.highlighted if self.highlighted is not None else 0
        return self.visible_commands[index]


class ComposerInput(Input):
    """Input that lets the app intercept approval keys and autocomplete keys."""

    BINDINGS: ClassVar[list[Binding]] = []

    async def _on_key(self, event: Key) -> None:
        hook = getattr(self.app, "handle_composer_key", None)
        if hook is not None and hook(event):
            event.stop()
            event.prevent_default()
            return
        await super()._on_key(event)

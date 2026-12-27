"""Modal pickers for the par terminal UI."""
from __future__ import annotations

from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from par.tui.widgets import Choice


class PickerScreen(ModalScreen[str | None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True)
    ]

    def __init__(self, title: str, choices: list[Choice]) -> None:
        super().__init__()
        self.picker_title = title
        self.choices = choices

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.picker_title, id="picker-title")
            option_list = OptionList(
                *[
                    Option(choice.label, id=choice.value)
                    for choice in self.choices
                ],
                classes="picker-list",
                id="picker-options",
            )
            yield option_list

    def on_mount(self) -> None:
        options = self.query_one("#picker-options", OptionList)
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("y", "yes", "Yes"),
        Binding("n", "no", "No"),
        Binding("escape", "no", "Cancel"),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        yield Static(self.message, id="confirm-message")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


def parse_choice_list(items: list[dict[str, Any]], kind: str) -> list[Choice]:
    choices: list[Choice] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = str(item.get("session_id") or item.get("id") or item.get("name") or "")
        if not value:
            continue
        if kind == "session":
            title = str(item.get("title") or item.get("custom_title") or "").strip()
            label = value if not title or title == value else f"{title} · {value}"
        else:
            label = str(item.get("label") or value)
        choices.append(Choice(value=value, label=label))
    return choices

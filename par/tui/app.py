"""Full-screen Textual application for the `par` CLI."""
from __future__ import annotations

import os
import subprocess
import threading
from typing import Any, ClassVar

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import Command
from textual.containers import Horizontal
from textual.events import Key
from textual.widgets import Input

from par.client import ParClient
from par.tui.actions import SLASH_HANDLERS, ActionsMixin
from par.tui.autocomplete import SlashAutocomplete
from par.tui.events import TERMINAL_EVENTS, EventsMixin
from par.tui.screens import PickerScreen
from par.tui.widgets import (
    ApprovalBanner,
    AssistantTurnBlock,
    ChatView,
    CollapsedToolGroup,
    ContextSidebar,
    SessionTabBar,
    StatusBar,
    composer_input,
)


def _git_branch(cwd: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if out.returncode == 0:
            return out.stdout.strip() or "—"
    except (OSError, subprocess.SubprocessError):
        pass
    return "—"


class ParTuiApp(ActionsMixin, EventsMixin, App[int]):
    CSS_PATH = "styles.tcss"
    TITLE = "par"

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+b", "toggle_sidebar", "Toggle sidebar", show=False),
        Binding("ctrl+o", "toggle_tools", "Toggle tool outputs", show=False),
        Binding("ctrl+l", "clear_view", "Clear view", show=False),
        Binding("escape", "interrupt_turn", "Interrupt", show=False, priority=True),
        Binding("ctrl+y", "approve_yes", "Approve", show=False, priority=True),
        Binding("ctrl+a", "approve_always", "Always approve", show=False, priority=True),
        Binding("ctrl+n", "approve_no", "Reject", show=False, priority=True),
        Binding("ctrl+q", "quit_app", "Quit", show=False),
    ]

    def __init__(
        self,
        client: Any,
        session_id: str,
        *,
        model: str | None = None,
        server_url: str = "",
        cwd: str | None = None,
    ) -> None:
        super().__init__()
        self.client = client
        self.session_id = session_id
        self.model = model or ""
        self.server_url = server_url
        self.cwd = cwd or os.getcwd()
        self.turn_running = False
        self.worker_done = threading.Event()
        self.worker_done.set()
        self.interrupt_flag = threading.Event()
        self.current_group: CollapsedToolGroup | None = None
        self.current_assistant: AssistantTurnBlock | None = None
        self.session_items: list[dict[str, Any]] = []
        self._pending_shells: list[dict[str, Any]] = []
        self._step_seen = False
        self._suppress_autocomplete = False
        self.ui_state: dict[str, Any] = {
            "session_id": session_id,
            "model": self.model,
            "cwd": self.cwd,
            "branch": _git_branch(self.cwd),
            "running": False,
            "steps": 0,
            "shells": 0,
            "tokens": 0,
            "server_ok": True,
            "stream_ok": True,
        }

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield SessionTabBar(id="tabbar")
        with Horizontal(id="body"):
            yield ChatView(id="chat-scroll")
            yield ContextSidebar(id="sidebar")
        yield ApprovalBanner(id="approval")
        yield SlashAutocomplete(id="slash-autocomplete")
        yield composer_input()
        yield StatusBar(id="statusbar")

    def on_mount(self) -> None:
        self._render_state()
        self.query_one("#composer", Input).focus()
        self._load_context()
        self._load_sessions()

    def on_resize(self, event: Any) -> None:
        narrow = event.size.width < 95
        for screen in self.screen_stack:
            screen.set_class(narrow, "narrow")

    def _render_state(self) -> None:
        try:
            self.query_one(ContextSidebar).refresh_sidebar(self.ui_state)
            self.query_one(StatusBar).update_status(self.ui_state)
        except Exception:  # noqa: BLE001 - widgets may not be mounted yet
            return

    # ------------------------------------------------------------- background
    @work(thread=True, exclusive=True, group="context")
    def _load_context(self) -> None:
        workspace = ""
        costs: dict[str, Any] = {}
        server_ok = False
        snapshot: dict[str, Any] = {}
        models: list[dict[str, Any]] = []
        try:
            payload = self.client.get_workspace(session_id=self.session_id)
            if isinstance(payload, dict):
                parts = [str(payload.get("kind") or "local")]
                if payload.get("node"):
                    parts.append(str(payload["node"]))
                parts.append(str(payload.get("display_uri") or payload.get("root") or "—"))
                workspace = " · ".join(parts)
            server_ok = True
        except Exception:  # noqa: BLE001 - sidebar degrades gracefully
            server_ok = False
        try:
            costs = self.client.get_costs(limit=5) or {}
        except Exception:  # noqa: BLE001 - costs are optional
            costs = {}
        try:
            snapshot = self.client.get_session(self.session_id) or {}
        except Exception:  # noqa: BLE001 - title/model optional
            snapshot = {}
        if not (self.model or snapshot.get("model")):
            try:
                models = list(self.client.list_models() or [])
            except Exception:  # noqa: BLE001 - models optional
                models = []
        self.call_from_thread(
            self._apply_context, workspace, costs, server_ok, snapshot, models
        )

    def _apply_context(
        self,
        workspace: str,
        costs: dict[str, Any],
        server_ok: bool,
        snapshot: dict[str, Any] | None = None,
        models: list[dict[str, Any]] | None = None,
    ) -> None:
        self.ui_state["workspace"] = workspace or "local · —"
        self.ui_state["server_ok"] = server_ok
        usage = costs.get("usage") if isinstance(costs.get("usage"), dict) else {}
        if usage:
            self.ui_state["tokens"] = usage.get("total_tokens", self.ui_state["tokens"])
            self.ui_state["cost"] = usage.get("total_cost", "—")
        snapshot = snapshot or {}
        if snapshot.get("title"):
            self.ui_state["title"] = str(snapshot["title"])
        model = self.ui_state.get("model") or snapshot.get("model")
        if not model and models:
            first = models[0]
            if isinstance(first, dict):
                model = first.get("id") or first.get("name") or first.get("model")
            elif isinstance(first, str):
                model = first
        if model:
            self.model = str(model)
            self.ui_state["model"] = self.model
        self._render_state()

    @work(thread=True, exclusive=True, group="sessions")
    def _load_sessions(self) -> None:
        try:
            sessions = self.client.list_sessions()
        except Exception:  # noqa: BLE001 - tabs degrade gracefully
            sessions = [{"session_id": self.session_id}]
        self.call_from_thread(self._apply_sessions, list(sessions or []))

    def _apply_sessions(self, sessions: list[dict[str, Any]]) -> None:
        self.session_items = sessions
        self.query_one(SessionTabBar).set_sessions(sessions, self.session_id)

    @work(thread=True, exclusive=True, group="context")
    def _refresh_costs(self) -> None:
        try:
            costs = self.client.get_costs(limit=5) or {}
        except Exception:  # noqa: BLE001 - costs are optional
            return
        self.call_from_thread(self._apply_costs, costs)

    def _apply_costs(self, costs: dict[str, Any]) -> None:
        usage = costs.get("usage") if isinstance(costs.get("usage"), dict) else {}
        if usage:
            self.ui_state["tokens"] = usage.get("total_tokens", self.ui_state["tokens"])
            self.ui_state["cost"] = usage.get("total_cost", "—")
            self._render_state()

    # ------------------------------------------------------------------ input
    def handle_composer_key(self, event: Key) -> bool:
        popup = self.query_one(SlashAutocomplete)
        if popup.is_open:
            if event.key == "down":
                popup.move(1)
                return True
            if event.key == "up":
                popup.move(-1)
                return True
            if event.key == "tab":
                self._complete_slash(popup.highlighted_command())
                return True
            if event.key == "escape":
                popup.hide_popup()
                return True
            if event.key == "enter":
                command = popup.highlighted_command()
                composer = self.query_one("#composer", Input)
                if command and command != composer.value:
                    self._complete_slash(command)
                    return True
        composer = self.query_one("#composer", Input)
        if (
            composer.value == ""
            and self.ui_state.get("approval_run_id")
            and event.key in ("y", "a", "n")
        ):
            if event.key == "y":
                self.decide_approval(True, False)
            elif event.key == "a":
                self.decide_approval(True, True)
            else:
                self.decide_approval(False, False)
            return True
        return False

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._suppress_autocomplete:
            return
        popup = self.query_one(SlashAutocomplete)
        value = event.value
        if value.startswith("/") and " " not in value and "\n" not in value:
            popup.show_for(value)
        else:
            popup.hide_popup()

    def _complete_slash(self, command: str) -> None:
        popup = self.query_one(SlashAutocomplete)
        popup.hide_popup()
        if not command:
            return
        composer = self.query_one("#composer", Input)
        self._suppress_autocomplete = True
        try:
            composer.value = command
            composer.cursor_position = len(command)
        finally:
            self._suppress_autocomplete = False

    def on_option_list_option_selected(self, event: Any) -> None:
        option_id = getattr(getattr(event, "option", None), "id", "") or ""
        if option_id:
            self._complete_slash(str(option_id))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        self.query_one(SlashAutocomplete).hide_popup()
        event.input.value = ""
        if not text:
            return
        if text.startswith("/"):
            self._handle_slash(text)
            return
        if text[0] in "$!" and len(text) > 1:
            self._handle_local_shell(text[1:].strip())
            return
        self.start_turn(text)

    # ------------------------------------------------------------ local input
    def _handle_slash(self, text: str) -> None:
        parts = text.split(maxsplit=1)
        name = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        handler_name = SLASH_HANDLERS.get(name)
        if handler_name:
            if name == "/workspace":
                self.cmd_workspace(arg)
            else:
                getattr(self, handler_name)()
        else:
            self.start_turn(text)

    def _handle_local_shell(self, command: str) -> None:
        if not command:
            return
        chat = self.query_one(ChatView)
        chat.add_user(f"$ {command}")
        card = chat.add_command_output(command)
        self._run_local_shell(command, card)

    @work(thread=True, exclusive=False, group="local-shell")
    def _run_local_shell(self, command: str, card: Any) -> None:
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=self.cwd,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            ok = proc.returncode == 0
            output = {"stdout": proc.stdout, "stderr": proc.stderr}
        except Exception as exc:  # noqa: BLE001 - local shell must not crash the UI
            ok = False
            output = {"stdout": "", "stderr": str(exc)}
        self.call_from_thread(card.set_result, ok, output, "")

    # ------------------------------------------------------------------- turn
    def start_turn(self, prompt: str) -> None:
        if self.turn_running:
            return
        chat = self.query_one(ChatView)
        chat.add_user(prompt)
        self.current_assistant = chat.add_assistant()
        self.current_group = None
        self._pending_shells = []
        self._step_seen = False
        self.turn_running = True
        self.interrupt_flag.clear()
        self.worker_done.clear()
        self.ui_state.update(running=True, steps=0, shells=0, stream_ok=True)
        self._render_state()
        self._run_turn(prompt)

    @work(thread=True, exclusive=True, group="turn")
    def _run_turn(self, prompt: str) -> None:
        try:
            snapshot = self.client.get_session(self.session_id) or {}
            after = int(snapshot.get("last_event_id") or 0)
            self.client.submit_message(
                self.session_id, prompt, model=self.model or None
            )
            for envelope in self.client.iter_events(
                self.session_id,
                after=after,
                follow=True,
                stop_event=self.interrupt_flag,
            ):
                self.call_from_thread(self._apply_event, envelope)
                if str(envelope.get("event") or "") in TERMINAL_EVENTS:
                    break
        except Exception as exc:  # noqa: BLE001 - TUI must not crash on stream errors
            self.call_from_thread(self._turn_error, str(exc))
        finally:
            self.worker_done.set()
            self.call_from_thread(self._turn_finished)

    def _turn_error(self, message: str) -> None:
        if self.current_assistant is not None:
            self.current_assistant.append_text(f"\n[error] {message}")

    def _turn_finished(self) -> None:
        self.turn_running = False
        self.ui_state["running"] = False
        try:
            self.query_one("#composer", Input).focus()
        except Exception:  # noqa: BLE001 - shutting down
            self.ui_state["composer_ready"] = False
        self._render_state()
        self._refresh_costs()

    # ----------------------------------------------------------------- events
    def on_button_pressed(self, event: Any) -> None:
        button_id = str(getattr(event.button, "id", "") or "")
        if not button_id.startswith("tab-"):
            return
        tabbar = self.query_one(SessionTabBar)
        index = int(button_id.rsplit("-", 1)[1])
        if 0 <= index < len(tabbar._ids):
            self.switch_session(tabbar._ids[index])

    # ---------------------------------------------------------------- actions
    def action_interrupt_turn(self) -> None:
        popup = self.query_one(SlashAutocomplete)
        if popup.is_open:
            popup.hide_popup()
            return
        if len(self.screen_stack) > 1:
            top = self.screen
            if isinstance(top, PickerScreen):
                top.dismiss(None)
            else:
                top.dismiss()
            return
        if not self.turn_running:
            return
        self.interrupt_flag.set()
        if self.current_assistant is not None:
            self.current_assistant.append_text("\n[cancelled]")
        try:
            self.client.cancel_session(self.session_id)
        except Exception:  # noqa: BLE001 - cancel is best-effort
            self.ui_state["cancel_failed"] = True
        self.ui_state["running"] = False
        self._render_state()

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one(ContextSidebar)
        sidebar.display = not sidebar.display

    def action_toggle_tools(self) -> None:
        groups = list(self.query(CollapsedToolGroup))
        if not groups:
            return
        all_expanded = all(group.expanded for group in groups)
        for group in groups:
            group.toggle(not all_expanded)

    def action_clear_view(self) -> None:
        self.query_one(ChatView).clear_all()
        self.current_assistant = None
        self.current_group = None

    def action_approve_yes(self) -> None:
        self.decide_approval(True, False)

    def action_approve_always(self) -> None:
        self.decide_approval(True, True)

    def action_approve_no(self) -> None:
        self.decide_approval(False, False)

    def action_quit_app(self) -> None:
        self.exit(0)

    # ---------------------------------------------------------------- palette
    def get_system_commands(self, screen: Any):
        yield from super().get_system_commands(screen)
        yield Command("Switch Session", "Pick another shared session", self.action_switch_session)
        yield Command("New Session", "Create a new session", self.action_new_session)
        yield Command("Switch Model", "Pick a model for this session", self.action_switch_model)
        yield Command("Switch Workspace", "Inspect or pick a workspace", self.action_switch_workspace)
        yield Command("Toggle Sidebar", "Show or hide the context sidebar", self.action_toggle_sidebar)
        yield Command("Toggle All Tool Outputs", "Expand or collapse tool groups", self.action_toggle_tools)
        yield Command("Clear View", "Clear the chat viewport", self.action_clear_view)


def run_tui(
    client: ParClient,
    session_id: str,
    *,
    model: str | None = None,
    server_url: str = "",
) -> int:
    app = ParTuiApp(
        client, session_id, model=model, server_url=server_url
    )
    return int(app.run() or 0)

"""Session, model and workspace picker actions for the par TUI."""
from __future__ import annotations

from typing import Any

from textual import work

from par.tui.autocomplete import SLASH_COMMANDS
from par.tui.screens import PickerScreen, parse_choice_list
from par.tui.widgets import ChatView, ContextSidebar, SessionSelected

SLASH_HANDLERS = {
    "/quit": "cmd_quit",
    "/exit": "cmd_quit",
    "/clear": "cmd_clear",
    "/sessions": "cmd_sessions",
    "/resume": "cmd_sessions",
    "/new": "cmd_new",
    "/model": "cmd_model",
    "/workspace": "cmd_workspace",
    "/help": "cmd_help",
    "/approve": "cmd_approve",
    "/reject": "cmd_reject",
    "/cost": "cmd_cost",
    "/thinking": "cmd_thinking",
    "/settings": "cmd_settings",
}


class ActionsMixin:
    """Mixin holding the picking and switching actions of ParTuiApp."""

    def cmd_quit(self) -> None:
        self.exit(0)

    def cmd_clear(self) -> None:
        self.action_clear_view()

    def cmd_sessions(self) -> None:
        self.action_switch_session()

    def cmd_new(self) -> None:
        self.action_new_session()

    def cmd_model(self) -> None:
        self.action_switch_model()

    def cmd_workspace(self) -> None:
        self.action_switch_workspace()

    def help_markdown(self) -> str:
        rows = "\n".join(f"| `{name}` | {desc} |" for name, desc in SLASH_COMMANDS)
        return (
            "**Help**\n\n"
            "| Command | What it does |\n| --- | --- |\n"
            f"{rows}\n\n"
            "`$cmd` or `!cmd` runs a shell command locally in the current folder.\n"
            "Keys: `Esc` interrupt · `Ctrl+Y` approve · `Ctrl+N` reject · `Ctrl+P` palette."
        )

    def cmd_help(self) -> None:
        self.query_one(ChatView).add_markdown_note(self.help_markdown())

    def cmd_approve(self) -> None:
        if not self.decide_approval(True, False):
            self.query_one(ChatView).add_markdown_note("No pending approval for this session.")

    def cmd_reject(self) -> None:
        if not self.decide_approval(False, False):
            self.query_one(ChatView).add_markdown_note("No pending approval for this session.")

    def cmd_cost(self) -> None:
        self._refresh_costs()

    def cmd_thinking(self) -> None:
        self.query_one(ChatView).add_markdown_note(
            "Thinking output follows the model's stream; toggle verbosity with the model."
        )

    def cmd_settings(self) -> None:
        self.query_one(ChatView).add_markdown_note(
            "Use `Ctrl+P` for the command palette, or `/model`, `/workspace`, `/sessions`."
        )

    def on_session_selected(self, message: SessionSelected) -> None:
        self.switch_session(message.session_id)

    def switch_session(self, session_id: str) -> None:
        if not session_id or session_id == self.session_id or self.turn_running:
            return
        self.session_id = session_id
        self.ui_state["session_id"] = session_id
        self.query_one(ChatView).clear_all()
        self.current_assistant = None
        self.current_group = None
        self._load_context()
        self._load_sessions()
        self._render_state()

    def action_switch_session(self) -> None:
        self._load_sessions()

        def handle(result: str | None) -> None:
            if result:
                self.switch_session(result)

        sessions = self.session_items or [{"session_id": self.session_id}]
        choices = parse_choice_list(sessions, "session")
        self.push_screen(PickerScreen("Switch Session", choices), handle)

    def action_new_session(self) -> None:
        self._new_session_worker()

    @work(thread=True, exclusive=True, group="new-session")
    def _new_session_worker(self) -> None:
        try:
            created = self.client.create_session()
            sid = str(created.get("session_id") or created.get("id") or "")
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._turn_error, str(exc))
            return
        if sid:
            self.call_from_thread(self.switch_session, sid)

    def action_switch_model(self) -> None:
        self._model_list_worker()

    @work(thread=True, exclusive=True, group="models")
    def _model_list_worker(self) -> None:
        try:
            models = self.client.list_models()
        except Exception:  # noqa: BLE001
            models = []
        self.call_from_thread(self._show_model_picker, list(models or []))

    def _show_model_picker(self, models: list[dict[str, Any]]) -> None:
        choices = parse_choice_list(models, "model")
        if not choices:
            return

        def handle(result: str | None) -> None:
            if not result:
                return
            self.model = result
            self.ui_state["model"] = result
            self._render_state()
            try:
                self.client.patch_session(self.session_id, model=result)
            except Exception:  # noqa: BLE001
                self.ui_state["model_saved"] = False

        self.push_screen(PickerScreen("Switch Model", choices), handle)

    def action_switch_workspace(self) -> None:
        self._workspace_worker()

    @work(thread=True, exclusive=True, group="workspace")
    def _workspace_worker(self) -> None:
        try:
            payload = self.client.get_workspace(session_id=self.session_id)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._turn_error, str(exc))
            return
        self.call_from_thread(self._show_workspace_picker, payload)

    def _show_workspace_picker(self, payload: dict[str, Any]) -> None:
        root = str(payload.get("root") or payload.get("display_uri") or "")
        node = str(payload.get("node") or "")
        choices = []
        if root:
            label = f"local · {root}" if not node else f"ssh://{node} · {root}"
            choices.append(parse_choice_list(
                [{"id": root, "label": label}], "workspace"
            )[0])
        if not choices:
            return

        def handle(result: str | None) -> None:
            if not result:
                return
            self.ui_state["workspace"] = f"{'ssh://' + node if node else 'local'} · {result}"
            self._render_state()

        self.push_screen(PickerScreen("Switch Workspace", choices), handle)

    def toggle_sidebar(self) -> None:
        sidebar = self.query_one(ContextSidebar)
        sidebar.display = not sidebar.display

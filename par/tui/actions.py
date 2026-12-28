"""Session, model and workspace picker actions for the par TUI."""
from __future__ import annotations

from typing import Any

from textual import work

from par.tui.autocomplete import SLASH_COMMANDS
from par.tui.screens import PickerScreen, parse_choice_list
from par.tui.widgets import ChatView, Choice, ContextSidebar, SessionSelected

WORKSPACE_CURRENT = "__workspace_current__"
WORKSPACE_RESET = "__workspace_reset__"
SSH_NODE_PREFIX = "ssh-node:"
LOCAL_PREFIX = "local:"
SSH_PREFIX = "ssh:"


def _workspace_effective(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    effective = payload.get("effective")
    if isinstance(effective, dict) and effective:
        return effective
    return payload


def _workspace_display(payload: Any) -> str:
    effective = _workspace_effective(payload)
    return str(effective.get("display_uri") or effective.get("root") or "")


def parse_workspace_target(raw: str) -> tuple[str, str, str | None] | None:
    text = raw.strip()
    if not text:
        return None
    if text.startswith("ssh://"):
        rest = text[len("ssh://"):]
    elif text.startswith("ssh:"):
        rest = text[len("ssh:"):]
    else:
        return ("local", text, None)
    if not rest:
        return None
    if ":" in rest:
        node, root = rest.split(":", 1)
        root = root or "~"
    else:
        node, root = rest, "~"
    if not node:
        return None
    return ("ssh", root, node)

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

    def cmd_workspace(self, args: str = "") -> None:
        text = (args or "").strip()
        if not text:
            self.action_switch_workspace()
            return
        if text.lower() == "reset":
            self._workspace_reset_worker()
            return
        target = parse_workspace_target(text)
        if target is None:
            self._workspace_error(f"Invalid workspace target: {text}")
            return
        kind, root, node = target
        self._workspace_set_worker(kind, root, node)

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

    def _workspace_error(self, message: str) -> None:
        self.query_one(ChatView).add_markdown_note(f"**Workspace error:** {message}")

    def _workspace_done(self, payload: Any, message: str) -> None:
        display = _workspace_display(payload)
        if display:
            self.ui_state["workspace"] = display
        self._render_state()
        self.query_one(ChatView).add_markdown_note(message.format(display=display))

    @work(thread=True, exclusive=True, group="workspace")
    def _workspace_worker(self) -> None:
        try:
            payload = self.client.get_workspace(session_id=self.session_id)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._workspace_error, f"Could not load workspace: {exc}")
            return
        bookmarks: dict[str, Any] = {}
        nodes: list[Any] = []
        if hasattr(self.client, "list_workspace_bookmarks"):
            try:
                bookmarks = self.client.list_workspace_bookmarks(
                    target="local", session_id=self.session_id
                ) or {}
            except Exception as exc:  # noqa: BLE001
                bookmarks = {"error": str(exc)}
        if hasattr(self.client, "list_workspace_nodes"):
            try:
                nodes = list(self.client.list_workspace_nodes() or [])
            except Exception as exc:  # noqa: BLE001
                nodes = [{"_error": str(exc)}]
        self.call_from_thread(self._show_workspace_picker, payload, bookmarks, nodes)

    def _show_workspace_picker(
        self,
        payload: dict[str, Any],
        bookmarks: dict[str, Any] | None = None,
        nodes: list[Any] | None = None,
    ) -> None:
        current = _workspace_display(payload)
        choices: list[Choice] = []
        if current:
            choices.append(Choice(WORKSPACE_CURRENT, f"Current workspace (active): {current}"))
        choices.append(Choice(WORKSPACE_RESET, "Reset to default workspace"))
        bookmark_data = bookmarks if isinstance(bookmarks, dict) else {}
        for entry in bookmark_data.get("bookmarks") or []:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("path") or entry.get("root") or "")
            if not path:
                continue
            label = str(entry.get("label") or path)
            text = f"Local · {label} ({path})" if label != path else f"Local · {path}"
            choices.append(Choice(f"{LOCAL_PREFIX}{path}", text))
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("node_id") or node.get("id") or node.get("name") or "")
            if not node_id or node_id == "local" or node.get("is_self"):
                continue
            host = str(node.get("host") or node.get("hostname") or "")
            label = f"SSH · ssh:{node_id}" + (f" ({host})" if host else "")
            choices.append(Choice(f"{SSH_NODE_PREFIX}{node_id}", label))

        def handle(result: str | None) -> None:
            self._on_workspace_choice(result)

        self.push_screen(PickerScreen("Switch Workspace", choices), handle)

    def _on_workspace_choice(self, result: str | None) -> None:
        if not result or result == WORKSPACE_CURRENT:
            return
        if result == WORKSPACE_RESET:
            self._workspace_reset_worker()
            return
        if result.startswith(SSH_NODE_PREFIX):
            self._workspace_ssh_picker_worker(result[len(SSH_NODE_PREFIX):])
            return
        if result.startswith(SSH_PREFIX):
            node, _, root = result[len(SSH_PREFIX):].partition(":")
            if node:
                self._workspace_set_worker("ssh", root or "~", node)
            return
        if result.startswith(LOCAL_PREFIX):
            root = result[len(LOCAL_PREFIX):]
            if root:
                self._workspace_set_worker("local", root, None)

    @work(thread=True, exclusive=True, group="workspace")
    def _workspace_ssh_picker_worker(self, node: str) -> None:
        try:
            bookmarks = self.client.list_workspace_bookmarks(
                target=f"ssh:{node}", session_id=self.session_id
            ) or {}
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(
                self._workspace_error, f"Could not load ssh:{node} bookmarks: {exc}"
            )
            return
        self.call_from_thread(self._show_ssh_workspace_picker, node, bookmarks)

    def _show_ssh_workspace_picker(self, node: str, bookmarks: dict[str, Any]) -> None:
        choices = [Choice(f"ssh:{node}:~", f"~ (Home) · ssh://{node}:~")]
        for entry in (bookmarks or {}).get("bookmarks") or []:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("path") or entry.get("root") or "")
            if not path:
                continue
            label = str(entry.get("label") or path)
            text = f"{label} ({path})" if label != path else path
            choices.append(Choice(f"ssh:{node}:{path}", f"SSH · {text}"))

        def handle(result: str | None) -> None:
            self._on_workspace_choice(result)

        self.push_screen(PickerScreen(f"Workspace on ssh:{node}", choices), handle)

    @work(thread=True, exclusive=True, group="workspace")
    def _workspace_set_worker(
        self, kind: str, root: str, node: str | None = None
    ) -> None:
        try:
            payload = self.client.set_session_workspace(
                self.session_id, kind=kind, root=root, node=node, verify=True
            )
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._workspace_error, f"Workspace switch failed: {exc}")
            return
        self.call_from_thread(
            self._workspace_done, payload, "Workspace set to `{display}`."
        )

    @work(thread=True, exclusive=True, group="workspace")
    def _workspace_reset_worker(self) -> None:
        try:
            payload = self.client.reset_session_workspace(self.session_id)
            if not _workspace_display(payload):
                payload = self.client.get_workspace(session_id=self.session_id)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._workspace_error, f"Workspace reset failed: {exc}")
            return
        self.call_from_thread(
            self._workspace_done, payload, "Workspace reset to default: `{display}`."
        )

    def toggle_sidebar(self) -> None:
        sidebar = self.query_one(ContextSidebar)
        sidebar.display = not sidebar.display

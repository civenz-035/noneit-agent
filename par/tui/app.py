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
from textual.widgets import Input

from par.client import ParClient
from par.stream_clean import clean_text
from par.tui.screens import PickerScreen, parse_choice_list
from par.tui.widgets import (
    ApprovalBanner,
    AssistantTurnBlock,
    ChatView,
    CollapsedToolGroup,
    ContextSidebar,
    SessionSelected,
    SessionTabBar,
    StatusBar,
    composer_input,
)

TERMINAL_EVENTS = {"turn_complete", "turn_cancelled", "turn_error", "session_busy"}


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


class ParTuiApp(App[int]):
    CSS_PATH = "styles.tcss"
    TITLE = "par"

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+b", "toggle_sidebar", "Toggle sidebar", show=False),
        Binding("ctrl+o", "toggle_tools", "Toggle tool outputs", show=False),
        Binding("ctrl+l", "clear_view", "Clear view", show=False),
        Binding("escape", "interrupt_turn", "Interrupt", show=False, priority=True),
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
        yield composer_input()
        yield StatusBar(id="statusbar")

    def on_mount(self) -> None:
        self._render_state()
        composer = self.query_one("#composer", Input)
        composer.focus()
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
        self.call_from_thread(
            self._apply_context, workspace, costs, server_ok
        )

    def _apply_context(
        self, workspace: str, costs: dict[str, Any], server_ok: bool
    ) -> None:
        self.ui_state["workspace"] = workspace or "local · —"
        self.ui_state["server_ok"] = server_ok
        usage = costs.get("usage") if isinstance(costs.get("usage"), dict) else {}
        if usage:
            self.ui_state["tokens"] = usage.get("total_tokens", self.ui_state["tokens"])
            self.ui_state["cost"] = usage.get("total_cost", "—")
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

    # ------------------------------------------------------------------ input
    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text:
            return
        if text.startswith("/"):
            self._handle_slash(text)
            return
        event.input.disabled = True
        self.start_turn(text)

    def _handle_slash(self, text: str) -> None:
        name = text.split()[0].lower()
        if name in ("/quit", "/exit"):
            self.exit(0)
        elif name == "/clear":
            self.action_clear_view()
        elif name == "/sessions":
            self.action_switch_session()
        elif name == "/model":
            self.action_switch_model()
        elif name == "/workspace":
            self.action_switch_workspace()
        else:
            self.start_turn(text)

    def start_turn(self, prompt: str) -> None:
        if self.turn_running:
            return
        chat = self.query_one(ChatView)
        chat.add_user(prompt)
        self.current_assistant = chat.add_assistant()
        self.current_group = None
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
            composer = self.query_one("#composer", Input)
            composer.disabled = False
            composer.focus()
        except Exception:  # noqa: BLE001 - shutting down
            self.ui_state["composer_ready"] = False
        self._render_state()

    # ----------------------------------------------------------------- events
    def _apply_event(self, envelope: dict[str, Any]) -> None:
        name = str(envelope.get("event") or "")
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        if name == "token":
            text = str(data.get("text") or "")
            if text and self.current_assistant is not None:
                self.current_assistant.append_text(text)
        elif name in ("tool_start", "tool_call"):
            tool_name = str(data.get("name") or "tool")
            if self.current_group is None:
                self.current_group = self.query_one(ChatView).add_tool_group()
            self.current_group.add_tool(tool_name, data.get("arguments", data.get("args")))
        elif name in ("tool_end", "tool_result"):
            ok = data.get("is_error")
            ok = True if ok is None and "ok" not in data else bool(data.get("ok"))
            ok = not bool(data.get("is_error")) if "is_error" in data else bool(data.get("ok", True))
            if self.current_group is not None:
                self.current_group.complete_last(
                    ok, data.get("output", ""), data.get("error", "")
                )
            if str(data.get("name") or "").lower() in ("shell", "run_command", "bash"):
                self.ui_state["shells"] = int(self.ui_state.get("shells", 0)) + 1
        elif name in ("approval_required", "awaiting_approval"):
            run_id = str(
                data.get("run_id")
                or data.get("approval_run_id")
                or envelope.get("run_id")
                or ""
            )
            calls = data.get("pending_tool_calls") or []
            names = [
                str(call.get("name") or "tool")
                for call in calls
                if isinstance(call, dict)
            ]
            desc = f"Approve {', '.join(names) or 'tool call'} ({run_id})?"
            self._resolve_or_show_approval(run_id, desc)
        elif name == "approval_resolved":
            self.query_one(ApprovalBanner).hide_request()
        elif name in TERMINAL_EVENTS or name in ("final_answer", "max_steps"):
            answer = str(data.get("answer") or "")
            if self.current_assistant is not None:
                self.current_assistant.finish(clean_text(answer))
            if name in TERMINAL_EVENTS:
                self.ui_state["running"] = False
                self._render_state()
        elif name == "step_started":
            step = data.get("step_number", envelope.get("step_number"))
            if step is not None:
                self.ui_state["steps"] = int(step)
        self._render_state()

    def _resolve_or_show_approval(self, run_id: str, desc: str) -> None:
        self.query_one(ApprovalBanner).show_request(run_id, desc)
        self.ui_state["approval_run_id"] = run_id
        self.ui_state["pending_approvals"] = 1
        self._render_state()

    def on_button_pressed(self, event: Any) -> None:
        button_id = str(getattr(event.button, "id", "") or "")
        if button_id.startswith("tab-"):
            tabbar = self.query_one(SessionTabBar)
            index = int(button_id.rsplit("-", 1)[1])
            if 0 <= index < len(tabbar._ids):
                self.switch_session(tabbar._ids[index])
            return
        mapping = {
            "approve-yes": (True, False),
            "approve-always": (True, True),
            "approve-no": (False, False),
        }
        if button_id in mapping:
            approved, always = mapping[button_id]
            banner = self.query_one(ApprovalBanner)
            run_id = banner.approval_run_id or str(
                self.ui_state.get("approval_run_id") or ""
            )
            banner.hide_request()
            self.ui_state["pending_approvals"] = 0
            self._render_state()
            if run_id:
                self._resolve_approval_worker(run_id, approved, always)

    @work(thread=True, exclusive=False, group="approval")
    def _resolve_approval_worker(
        self, run_id: str, approved: bool, always: bool
    ) -> None:
        try:
            self.client.resolve_approval(
                self.session_id,
                run_id,
                approved,
                reason=None if approved else "Rejected in TUI",
            )
            if always:
                self.ui_state["auto_approve"] = True
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._turn_error, str(exc))

    # ---------------------------------------------------------------- actions
    def action_interrupt_turn(self) -> None:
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

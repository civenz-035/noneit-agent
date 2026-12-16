"""Interactive `par` REPL: streaming turns, inline tool status, approvals, resume."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from par.client import ParAPIError, ParClient
from par.renderer import Renderer

TERMINAL_EVENTS = {"turn_complete", "turn_error", "turn_cancelled"}
SESSION_COMMANDS = (
    "/help",
    "/sessions",
    "/resume",
    "/new",
    "/status",
    "/cancel",
    "/approvals",
    "/approve",
    "/reject",
    "/model",
    "/history",
    "/exit",
    "/quit",
)

HELP_TEXT = """Commands:
  /sessions                 list shared sessions
  /resume [session_id]      attach to an existing session (no id = pick)
  /new [session_id]         start a fresh session
  /status                   server status and this session's state
  /history                  print persisted history again
  /cancel                   cancel the active turn in this session
  /approvals                list pending approvals for this session
  /approve [run_id] [why]   approve a paused tool call
  /reject [run_id] [why]    reject a paused tool call
  /model [name]             show or set the session model
  /help                     this help
  /exit                     leave (Ctrl+C cancels a running turn, Ctrl+D exits)"""


class Repl:
    """Interactive terminal client bound to one shared session at a time."""

    def __init__(
        self,
        client: ParClient,
        renderer: Optional[Renderer] = None,
        *,
        session_id: Optional[str] = None,
        resume: Optional[str] = None,
        model: Optional[str] = None,
        max_steps: int = 8,
        force_new: bool = False,
    ) -> None:
        self.client = client
        self.renderer = renderer or Renderer()
        self.initial_session = session_id
        self.resume = resume
        self.force_new = force_new
        self.model = model
        self.max_steps = max_steps
        self.client_id = f"par-{uuid4().hex[:8]}"
        self.session_id: Optional[str] = None
        self.session_model: Optional[str] = None
        self.busy = False
        self.last_event_id = 0
        self.pending_approvals: List[Dict[str, Any]] = []
        self._stop: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._generation = 0
        self._input_waiting = threading.Event()
        self._turn_done = threading.Event()
        self._own_wait = False
        self._active_run: Optional[str] = None
        self.renderer.max_steps = max_steps

    # -- lifecycle -------------------------------------------------------

    @property
    def _short_id(self) -> str:
        sid = self.session_id or ""
        return sid if len(sid) <= 18 else "…" + sid[-16:]

    @property
    def prompt(self) -> str:
        arrow = "›" if self.renderer.unicode else ">"
        return f"par[{self._short_id}] {arrow} "

    def _deep_stop(self) -> None:
        self._generation += 1
        if self._stop is not None:
            self._stop.set()
        self._stop = None
        self._thread = None

    def _pick_resume_session(self) -> Optional[str]:
        data = self.client.list_sessions()
        sessions = data.get("sessions") or []
        if not sessions:
            self.renderer.line("No sessions to resume. Use /new to start one.", "yellow")
            return None
        self.renderer.line("Sessions:", "dim")
        for index, item in enumerate(sessions[:20], start=1):
            active = " *active*" if item.get("active") else ""
            preview = item.get("preview") or ""
            self.renderer.line(
                f"  {index}. {item.get('session_id')} "
                f"[{item.get('origin', 'web')}] msgs={item.get('message_count', 0)}{active} "
                f"{preview}",
                "dim",
            )
        try:
            choice = input("resume [Enter = 1, number, or id]: ").strip()
        except (EOFError, KeyboardInterrupt):
            self.renderer.line("")
            return None
        if not choice:
            return str(sessions[0].get("session_id"))
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= min(len(sessions), 20):
                return str(sessions[idx - 1].get("session_id"))
            self.renderer.line("Invalid session number.", "yellow")
            return None
        return choice

    def attach(self, session_id: str, snapshot: Optional[Dict[str, Any]] = None) -> None:
        self._deep_stop()
        if snapshot is None:
            snapshot = self.client.get_session(session_id)
        if not snapshot.get("exists") and not (snapshot.get("messages") or snapshot.get("active_turn")):
            raise ParAPIError(f"Session '{session_id}' not found", status=404)

        self.session_id = session_id
        self.session_model = snapshot.get("model")
        self.pending_approvals = list(snapshot.get("pending_approvals") or [])
        messages = snapshot.get("messages") or []
        if messages:
            self.renderer.line(
                f"--- history ({len(messages)} messages) ---", "dim"
            )
            self.renderer.render_history(messages)
            self.renderer.line("--- live ---", "dim")

        active = snapshot.get("active_turn")
        if isinstance(active, dict):
            start_id = active.get("start_event_id") or 0
            after = max(0, int(start_id) - 1) if start_id else 0
            self.busy = True
            self._active_run = active.get("run_id")
            self.renderer.line(
                f"[session {session_id}] active turn {active.get('run_id')} from "
                f"{active.get('source')} is streaming",
                "dim",
            )
        else:
            after = int(snapshot.get("last_event_id") or 0)
            self.busy = False
            self._active_run = None
            self.renderer.line(f"[session {session_id}] attached", "dim")

        self.last_event_id = after
        self._turn_done.clear()
        self.renderer.set_session(session_id, self.session_model)
        stop = threading.Event()
        self._stop = stop
        generation = self._generation

        def on_event(event: Dict[str, Any]) -> None:
            self._handle_event(generation, event)

        def on_state(kind: str, message: Optional[str]) -> None:
            if generation != self._generation:
                return
            if kind == "reconnecting":
                self.renderer.line(f"[stream] reconnecting… {message or ''}".rstrip(), "dim")
            elif kind == "error":
                self.renderer.line(f"[stream] error: {message}", "red")

        thread = threading.Thread(
            target=self.client.watch_session,
            args=(session_id, after),
            kwargs={
                "on_event": on_event,
                "on_state": on_state,
                "stop_event": stop,
            },
            daemon=True,
            name="par-sse",
        )
        self._thread = thread
        thread.start()

    # -- event handling --------------------------------------------------

    def _handle_event(self, generation: int, event: Dict[str, Any]) -> None:
        if generation != self._generation:
            return
        event_id = event.get("event_id")
        if isinstance(event_id, int):
            if event_id <= self.last_event_id:
                return
            self.last_event_id = event_id
        name = event.get("event")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}

        if name == "turn_started":
            self.busy = True
            self._active_run = data.get("run_id")
        elif name == "turn_complete":
            self.busy = False
            self._active_run = None
            approval = data.get("approval")
            if data.get("stop_reason") == "awaiting_approval" and isinstance(approval, dict):
                self._remember_approval(approval)
        elif name in ("turn_error", "turn_cancelled"):
            self.busy = False
            self._active_run = None
        elif name == "approval_required":
            approval = {
                "run_id": data.get("run_id"),
                "pending_tool_calls": data.get("pending_tool_calls") or [],
            }
            if approval["run_id"]:
                self._remember_approval(approval)
        elif name == "approval_resolved":
            resolved = data.get("approval_run_id")
            self.pending_approvals = [
                item
                for item in self.pending_approvals
                if item.get("run_id") != resolved
            ]

        self.renderer.render_event(event, own_client_id=self.client_id)

        if name in TERMINAL_EVENTS:
            if self._input_waiting.is_set():
                self.renderer.write_prompt(self.prompt)
            self._turn_done.set()

    def _remember_approval(self, approval: Dict[str, Any]) -> None:
        run_id = approval.get("run_id")
        if not run_id:
            return
        self.pending_approvals = [
            item for item in self.pending_approvals if item.get("run_id") != run_id
        ]
        self.pending_approvals.append(approval)

    # -- commands --------------------------------------------------------

    def _submit(self, text: str) -> None:
        if self.busy:
            self.renderer.line(
                "This session has an active turn. Wait for it to finish or /cancel.",
                "yellow",
            )
            return
        payload: Dict[str, Any] = {
            "prompt": text,
            "max_steps": self.max_steps,
            "client_id": self.client_id,
            "message_id": f"msg_{uuid4().hex}",
        }
        if self.model:
            payload["model"] = self.model
        self.busy = True
        self._turn_done.clear()
        self.renderer.turn_local_start(model=self.model or self.session_model)
        try:
            response = self.client.post_message(self.session_id or "", payload)
        except ParAPIError as exc:
            self.busy = False
            self.renderer.set_session(self.session_id, self.session_model)
            if exc.is_busy:
                self.busy = True
                turn = exc.active_turn or {}
                self._active_run = turn.get("run_id")
                self.renderer.line(
                    "Session is busy: another client is already running a turn"
                    + (f" (source={turn.get('source')}, run={turn.get('run_id')})" if turn else "")
                    + ". Wait or run /cancel.",
                    "yellow",
                )
                return
            raise
        self._own_wait = True
        if self.busy:
            self._active_run = response.get("run_id")

    def _wait_turn(self) -> None:
        """Hold the prompt until the turn we started reaches a terminal event."""
        cancelled_at: Optional[float] = None
        while self.busy:
            try:
                if self._turn_done.wait(0.1):
                    break
            except KeyboardInterrupt:
                if cancelled_at is None:
                    try:
                        self._cancel()
                    except ParAPIError as exc:
                        self.renderer.line(f"Cancel failed: {exc}", "red")
                        break
                    cancelled_at = time.monotonic()
            if cancelled_at is not None and time.monotonic() - cancelled_at > 10:
                self.busy = False
                break
        self._own_wait = False

    def _cancel(self) -> None:
        result = self.client.cancel(self.session_id or "")
        if result.get("cancelled"):
            self.renderer.line("[cancel requested]", "yellow")
        else:
            self.renderer.line("No active turn to cancel.", "dim")

    def _print_sessions(self) -> None:
        data = self.client.list_sessions()
        sessions = data.get("sessions") or []
        if not sessions:
            self.renderer.line("No sessions.", "dim")
            return
        for item in sessions:
            marker = "*" if item.get("session_id") == self.session_id else " "
            active = " active" if item.get("active") else ""
            preview = (item.get("preview") or "").replace("\n", " ")[:80]
            self.renderer.line(
                f"{marker} {item.get('session_id')} [{item.get('origin', 'web')}] "
                f"msgs={item.get('message_count', 0)}{active}  {preview}",
                "cyan" if marker == "*" else None,
            )

    def _print_status(self) -> None:
        status = self.client.status()
        snapshot = self.client.get_session(self.session_id or "")
        self.renderer.line(f"url: {self.client.base_url}")
        self.renderer.line(f"app: {status.get('app')} env={status.get('env')} model={status.get('model')}")
        self.renderer.line(
            f"session: {self.session_id} model={snapshot.get('model') or '(default)'} "
            f"messages={len(snapshot.get('messages') or [])} busy={self.busy}"
        )
        turn = snapshot.get("active_turn")
        if isinstance(turn, dict):
            self.renderer.line(
                f"active turn: {turn.get('run_id')} source={turn.get('source')} started={turn.get('started_at')}"
            )
        approvals = snapshot.get("pending_approvals") or []
        self.renderer.line(f"pending approvals (this session): {len(approvals)}")

    def _resolve_approval(self, approved: bool, args: List[str]) -> None:
        run_id = args[0] if args else None
        reason = " ".join(args[1:]) if len(args) > 1 else None
        if not run_id:
            try:
                snapshot = self.client.get_session(self.session_id or "")
                pending = snapshot.get("pending_approvals") or []
            except ParAPIError as exc:
                self.renderer.line(f"Error: {exc}", "red")
                return
            if len(pending) == 1:
                run_id = pending[0].get("run_id") or pending[0].get("id")
            elif not pending:
                self.renderer.line("No pending approvals for this session.", "yellow")
                return
            else:
                self.renderer.line(
                    "Multiple approvals pending; pass a run_id: "
                    + ", ".join(str(item.get("run_id")) for item in pending),
                    "yellow",
                )
                return
        if not run_id:
            self.renderer.line("Could not determine approval run_id.", "yellow")
            return
        self.busy = True
        self._turn_done.clear()
        self.renderer.turn_local_start(model=self.model or self.session_model)
        try:
            response = self.client.resolve_approval(
                self.session_id or "",
                run_id,
                approved,
                reason=reason,
                client_id=self.client_id,
            )
        except ParAPIError as exc:
            self.busy = False
            self.renderer.set_session(self.session_id, self.session_model)
            if exc.is_busy:
                self.renderer.line(
                    "Session is busy; wait for the active turn or /cancel first.",
                    "yellow",
                )
                return
            raise
        self._own_wait = True
        self.renderer.claim_turn(response.get("turn_id"))
        if self.busy:
            self._active_run = response.get("run_id")
        self.renderer.line(
            f"[approval {'approved' if approved else 'rejected'} for {run_id}]",
            "dim",
        )

    def _handle_command(self, line: str) -> bool:
        parts = line.strip().split(None, 2)
        command = parts[0].lower()
        arg1 = parts[1] if len(parts) > 1 else ""
        approve_args = parts[1:]
        handlers = {
            "/exit": self._cmd_exit,
            "/quit": self._cmd_exit,
            "/help": self._cmd_help,
            "/sessions": self._cmd_sessions,
            "/status": self._cmd_status,
            "/history": self._cmd_history,
            "/cancel": self._cmd_cancel,
            "/approvals": self._cmd_approvals,
            "/approve": lambda: self._resolve_approval(True, approve_args),
            "/reject": lambda: self._resolve_approval(False, approve_args),
            "/model": lambda: self._cmd_model(arg1),
            "/resume": lambda: self._cmd_resume(arg1),
            "/new": lambda: self._cmd_new(arg1),
        }
        handler = handlers.get(command)
        if handler is None:
            self.renderer.line(f"Unknown command {command}. Type /help.", "yellow")
            return True
        result = handler()
        return True if result is None else result

    def _cmd_exit(self) -> bool:
        return False

    def _cmd_help(self) -> None:
        self.renderer.line(HELP_TEXT)

    def _cmd_sessions(self) -> None:
        self._print_sessions()

    def _cmd_status(self) -> None:
        self._print_status()

    def _cmd_history(self) -> None:
        snapshot = self.client.get_session(self.session_id or "")
        self.renderer.render_history(snapshot.get("messages") or [])

    def _cmd_cancel(self) -> None:
        self._cancel()

    def _cmd_approvals(self) -> None:
        snapshot = self.client.get_session(self.session_id or "")
        pending = snapshot.get("pending_approvals") or []
        if not pending:
            self.renderer.line("No pending approvals for this session.", "dim")
        for item in pending:
            self.renderer.line(json.dumps(item, ensure_ascii=False))

    def _cmd_model(self, arg1: str) -> None:
        if not arg1:
            snapshot = self.client.get_session(self.session_id or "")
            self.renderer.line(
                f"session model: {snapshot.get('model') or '(default)'} "
                f"cli override: {self.model or '(none)'}"
            )
            return
        self.client.update_session(self.session_id or "", {"model": arg1})
        self.session_model = arg1
        self.model = None
        self.renderer.set_session(self.session_id, arg1)
        self.renderer.line(f"session model set to {arg1}", "dim")

    def _cmd_resume(self, arg1: str) -> None:
        try:
            target = arg1 or self._pick_resume_session()
            if not target:
                return
            snapshot = self.client.get_session(target)
            if not snapshot.get("exists") and not snapshot.get("messages") and not snapshot.get("active_turn"):
                self.renderer.line(f"Session '{target}' not found.", "yellow")
                return
            self.attach(target, snapshot=snapshot)
        except ParAPIError as exc:
            self.renderer.line(f"Error: {exc}", "red")

    def _cmd_new(self, arg1: str) -> None:
        new_id = arg1 or f"par-{uuid4().hex[:12]}"
        try:
            existing = self.client.get_session(new_id)
            if existing.get("exists") or existing.get("messages") or existing.get("active_turn"):
                self.renderer.line(
                    f"Session '{new_id}' already exists; use /resume {new_id}.", "yellow"
                )
                return
            snapshot = self.client.create_session(
                new_id, model=self.model if self.model else None
            )
            self.attach(new_id, snapshot=snapshot)
        except ParAPIError as exc:
            self.renderer.line(f"Error: {exc}", "red")

    # -- main loop -------------------------------------------------------

    def _start_session(self) -> None:
        if self.force_new:
            if self.initial_session:
                existing = self.client.get_session(self.initial_session)
                if (
                    existing.get("exists")
                    or existing.get("messages")
                    or existing.get("active_turn")
                ):
                    self.renderer.line(
                        f"Session '{self.initial_session}' already exists; "
                        "use --resume to attach.",
                        "yellow",
                    )
                    raise SystemExit(1)
            snapshot = self.client.create_session(
                self.initial_session or None, model=self.model
            )
            self.attach(str(snapshot.get("session_id")), snapshot=snapshot)
            return
        if self.resume is not None:
            target = self.resume or self._pick_resume_session()
            if not target:
                raise SystemExit(1)
            snapshot = self.client.get_session(target)
            if not snapshot.get("exists") and not snapshot.get("messages") and not snapshot.get("active_turn"):
                self.renderer.line(f"Session '{target}' not found.", "yellow")
                raise SystemExit(1)
            self.attach(target, snapshot=snapshot)
            return
        if self.initial_session:
            snapshot = self.client.get_session(self.initial_session)
            if not (
                snapshot.get("exists")
                or snapshot.get("messages")
                or snapshot.get("active_turn")
            ):
                snapshot = self.client.create_session(
                    self.initial_session, model=self.model
                )
            self.attach(self.initial_session, snapshot=snapshot)
            return
        snapshot = self.client.create_session(None, model=self.model)
        self.attach(str(snapshot.get("session_id")), snapshot=snapshot)

    def run(self) -> int:
        self._start_session()
        self.renderer.line(
            f"par · {self.session_id} · {self.session_model or 'default'} · "
            f"{self.client.base_url}",
            "dim",
        )
        self.renderer.line("/help commands · /sessions · /exit", "dim")
        try:
            while True:
                self.renderer.prepare_prompt()
                self._input_waiting.set()
                try:
                    line = input(self.prompt)
                except EOFError:
                    self.renderer.line("")
                    break
                except KeyboardInterrupt:
                    self._input_waiting.clear()
                    self.renderer.prompt_done()
                    if self.busy:
                        try:
                            self._cancel()
                        except ParAPIError as exc:
                            self.renderer.line(f"Cancel failed: {exc}", "red")
                    else:
                        self.renderer.line(
                            "\nInput cleared. Type /exit or press Ctrl+D to quit.", "dim"
                        )
                    continue
                finally:
                    self._input_waiting.clear()
                    self.renderer.prompt_done()
                line = line.strip()
                if not line:
                    continue
                try:
                    if line.startswith("/"):
                        if not self._handle_command(line):
                            break
                    else:
                        self._submit(line)
                    if self._own_wait and self.busy:
                        self._wait_turn()
                except ParAPIError as exc:
                    self._own_wait = False
                    self.renderer.line(f"Error: {exc}", "red")
                except KeyboardInterrupt:
                    if self.busy:
                        self._cancel()
        finally:
            self._deep_stop()
            if self.session_id:
                self.renderer.line(
                    f"Resume later with: par --resume {self.session_id}", "dim"
                )
        return 0

"""SSE event handling, tool rendering, approvals and live metrics for the par TUI."""
from __future__ import annotations

from typing import Any

from textual import work

from par.render_helpers import summarize_arguments
from par.stream_clean import clean_text
from par.tui.widgets import (
    ApprovalBanner,
    ChatView,
    CollapsedToolGroup,
    CommandOutputCard,
)

SHELL_TOOLS = {"shell", "run_command", "bash"}
TERMINAL_EVENTS = {"turn_complete", "turn_cancelled", "turn_error", "session_busy"}


def _is_shell(name: str) -> bool:
    return name.lower() in SHELL_TOOLS


def _command_of(data: dict[str, Any]) -> str:
    args = data.get("arguments", data.get("args"))
    if isinstance(args, dict):
        for key in ("command", "cmd", "script"):
            if args.get(key):
                return str(args[key])
    if isinstance(args, str):
        return args
    for key in ("command", "cmd"):
        if data.get(key):
            return str(data[key])
    return ""


def _output_payload(data: dict[str, Any]) -> Any:
    output = data.get("output", "")
    if isinstance(output, dict):
        return output
    if data.get("stdout") or data.get("stderr") or data.get("exit_code") is not None:
        return {
            "stdout": data.get("stdout", output if isinstance(output, str) else ""),
            "stderr": data.get("stderr", ""),
            "exit_code": data.get("exit_code"),
        }
    return output


def describe_approval(run_id: str, data: dict[str, Any]) -> str:
    calls = data.get("pending_tool_calls") or data.get("tool_calls") or []
    parts: list[str] = []
    for call in calls:
        if not isinstance(call, dict):
            continue
        name = str(call.get("name") or "tool")
        preview = summarize_arguments(call.get("arguments", call.get("args")))
        parts.append(f"{name}: {preview}" if preview else name)
    if not parts:
        text = str(data.get("description") or data.get("message") or "")
        parts = [text] if text else ["tool call"]
    return f"Approve {', '.join(parts)} ({run_id})?"


class EventsMixin:
    """Applies SSE envelopes onto the chat view and sidebar state."""

    def _apply_event(self, envelope: dict[str, Any]) -> None:
        name = str(envelope.get("event") or "")
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        if name == "token":
            text = str(data.get("text") or "")
            if text and self.current_assistant is not None:
                self.current_assistant.append_text(text)
        elif name in ("tool_start", "tool_call"):
            self._on_tool_start(data)
        elif name in ("tool_end", "tool_result"):
            self._on_tool_end(data)
        elif name in ("approval_required", "awaiting_approval"):
            run_id = str(
                data.get("run_id")
                or data.get("approval_run_id")
                or envelope.get("run_id")
                or ""
            )
            self._resolve_or_show_approval(run_id, describe_approval(run_id, data))
        elif name == "approval_resolved":
            self._clear_approval()
        elif name in TERMINAL_EVENTS or name in ("final_answer", "max_steps"):
            answer = str(data.get("answer") or "")
            if self.current_assistant is not None:
                self.current_assistant.finish(clean_text(answer))
            self._record_usage(data)
            if name in TERMINAL_EVENTS:
                self.ui_state["running"] = False
        elif name == "step_started":
            self._record_step(data, envelope)
        self._render_state()

    # ------------------------------------------------------------------ tools
    def _tool_group(self) -> CollapsedToolGroup:
        if self.current_group is None:
            self.current_group = self.query_one(ChatView).add_tool_group()
        return self.current_group

    def _on_tool_start(self, data: dict[str, Any]) -> None:
        tool_name = str(data.get("name") or "tool")
        if not self._step_seen:
            self.ui_state["steps"] = int(self.ui_state.get("steps", 0)) + 1
        if _is_shell(tool_name):
            card = self.query_one(ChatView).add_command_output(_command_of(data))
            self._pending_shells.append({"name": tool_name, "card": card})
            return
        self._tool_group().add_tool(tool_name, data.get("arguments", data.get("args")))

    def _on_tool_end(self, data: dict[str, Any]) -> None:
        tool_name = str(data.get("name") or "tool")
        ok = not bool(data.get("is_error")) if "is_error" in data else bool(data.get("ok", True))
        output = _output_payload(data)
        if _is_shell(tool_name):
            card = self._take_pending_shell(tool_name)
            if card is None:
                card = self.query_one(ChatView).add_command_output(_command_of(data))
            card.set_result(ok, output, data.get("error", ""))
            self.ui_state["shells"] = int(self.ui_state.get("shells", 0)) + 1
            return
        group = self.current_group
        if group is not None:
            group.complete_last(ok, output, data.get("error", ""))

    def _take_pending_shell(self, tool_name: str) -> CommandOutputCard | None:
        for index in range(len(self._pending_shells) - 1, -1, -1):
            item = self._pending_shells[index]
            if item["name"] == tool_name:
                self._pending_shells.pop(index)
                return item["card"]
        return None

    # -------------------------------------------------------------- approvals
    def _resolve_or_show_approval(self, run_id: str, desc: str) -> None:
        self.query_one(ApprovalBanner).show_request(run_id, desc)
        self.ui_state["approval_run_id"] = run_id
        self.ui_state["pending_approvals"] = 1
        self._render_state()

    def _clear_approval(self) -> None:
        try:
            self.query_one(ApprovalBanner).hide_request()
        except Exception:  # noqa: BLE001 - widgets may not be mounted yet
            self.ui_state["banner_ready"] = False
        self.ui_state["approval_run_id"] = ""
        self.ui_state["pending_approvals"] = 0
        self._render_state()

    def decide_approval(self, approved: bool, always: bool = False) -> bool:
        run_id = str(self.ui_state.get("approval_run_id") or "")
        banner = self.query_one(ApprovalBanner)
        if not run_id:
            return False
        banner.hide_request()
        self.ui_state["approval_run_id"] = ""
        self.ui_state["pending_approvals"] = 0
        self._render_state()
        self._resolve_approval_worker(run_id, approved, always)
        return True

    def on_approval_decided(self, message: Any) -> None:
        run_id = message.run_id or str(self.ui_state.get("approval_run_id") or "")
        self._clear_approval()
        if run_id:
            self._resolve_approval_worker(run_id, message.approved, message.always)

    @work(thread=True, exclusive=False, group="approval")
    def _resolve_approval_worker(self, run_id: str, approved: bool, always: bool) -> None:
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

    # ---------------------------------------------------------------- metrics
    def _record_step(self, data: dict[str, Any], envelope: dict[str, Any]) -> None:
        self._step_seen = True
        step = data.get("step_number", envelope.get("step_number"))
        if step is not None:
            try:
                self.ui_state["steps"] = max(int(self.ui_state.get("steps", 0)), int(step))
            except (TypeError, ValueError):
                self.ui_state["steps"] = int(self.ui_state.get("steps", 0)) + 1
        else:
            self.ui_state["steps"] = int(self.ui_state.get("steps", 0)) + 1

    def _record_usage(self, data: dict[str, Any]) -> None:
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = usage.get("total_tokens", usage.get("tokens", data.get("tokens")))
        if tokens is not None:
            try:
                self.ui_state["tokens"] = int(tokens)
            except (TypeError, ValueError):
                pass
        cost = usage.get("total_cost", usage.get("cost", data.get("cost")))
        if cost is not None:
            self.ui_state["cost"] = cost

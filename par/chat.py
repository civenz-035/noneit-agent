"""Interactive REPL for shared sessions."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Callable, Optional, TextIO

try:
    import readline
except ImportError:  # pragma: no cover - Windows without readline
    readline = None  # type: ignore[assignment]

from par import __version__, picker, slash_commands
from par import sessions as session_ops
from par.approvals import (
    DECISION_ALWAYS,
    DECISION_PENDING,
    is_interactive,
    pending_hint,
    prompt_for_approval,
)
from par.attach import (
    attachment_ids_from_response,
    extract_attachment_refs,
)
from par.client import ApiError, ParClient
from par.render import Renderer

EventCallback = Optional[Callable[[dict[str, Any]], None]]


def _approval_handler(
    client: ParClient,
    state: dict[str, Any],
    renderer: Renderer,
    *,
    prompt_stream: TextIO | None,
):
    def on_approval(payload: dict[str, Any]) -> str:
        decision = prompt_for_approval(
            payload,
            auto_approve=bool(state.get("auto_approve")),
            output=sys.stderr,
            prompt_stream=prompt_stream,
        )
        if decision == DECISION_ALWAYS:
            state["auto_approve"] = True
        if decision == DECISION_PENDING:
            renderer.notice(pending_hint(str(state["session_id"]), payload))
        return decision

    return on_approval


def _resolve_resume_target(
    client: ParClient,
    renderer: Renderer,
    resume: Any,
    *,
    interactive: bool,
    input_fn: Callable[[str], str],
) -> str | None:
    if isinstance(resume, str) and resume.strip():
        return resume.strip()
    return session_ops.choose_resume_session(
        client,
        renderer,
        interactive=interactive,
        input_fn=input_fn,
    )


def run_chat(
    client: ParClient,
    renderer: Renderer,
    *,
    server_url: str = "",
    session_id: str | None = None,
    new_session: Any = None,
    resume: Any = None,
    model: str | None = None,
    verbose: bool = False,
    json_output: bool = False,
    on_event: EventCallback = None,
    input_fn: Callable[[str], str] = input,
    prompt_stream: TextIO | None = None,
) -> int:
    stream = sys.stdin if prompt_stream is None else prompt_stream
    interactive = is_interactive(stream)
    event_cb = on_event if json_output else None
    state: dict[str, Any] = {"session_id": "", "auto_approve": False}

    if new_session is not None:
        requested = new_session.strip() if isinstance(new_session, str) else ""
        target = requested or session_ops.generate_session_id()
        sid, snapshot, created = session_ops.ensure_session(
            client, target, new=True, model=model
        )
    elif session_id:
        sid, snapshot, created = session_ops.ensure_session(
            client, session_id, model=model
        )
    elif resume is not None:
        target = _resolve_resume_target(
            client,
            renderer,
            resume,
            interactive=interactive and not json_output,
            input_fn=input_fn,
        )
        if target:
            sid, snapshot, created = session_ops.ensure_session(
                client, target, model=model
            )
        else:
            sid, snapshot, created = session_ops.ensure_session(
                client, None, new=True, model=model
            )
    else:
        sid, snapshot, created = session_ops.ensure_session(
            client, None, new=True, model=model
        )
    state["session_id"] = sid
    approval_cb = _approval_handler(client, state, renderer, prompt_stream=stream)

    if not json_output:
        if renderer.plain:
            where = f" · {server_url}" if server_url else ""
            renderer.status(f"session {sid}{where}")
        else:
            title = str(snapshot.get("custom_title") or snapshot.get("title") or "")
            renderer.header(
                version=__version__,
                server=server_url,
                session_id=sid,
                title=title,
                model=str(model or snapshot.get("model") or ""),
                workspace=slash_commands.workspace_summary(client, sid),
            )
        if not created and (snapshot.get("messages") or []):
            renderer.history(snapshot.get("messages") or [])
        if snapshot.get("active_turn"):
            try:
                session_ops.watch_active_turn(
                    client,
                    sid,
                    snapshot,
                    renderer,
                    verbose=verbose,
                    on_approval=approval_cb,
                    on_event=event_cb,
                )
            except ApiError as exc:
                renderer.error(str(exc))

    while True:
        label = f"par [{state['session_id']}]> " if interactive and not json_output else ""
        try:
            raw = input_fn(label)
        except EOFError:
            if interactive and not json_output:
                renderer.line()
            return 0
        except KeyboardInterrupt:
            if interactive:
                renderer.blank()
                continue
            return 130
        text = raw.strip()
        if not text:
            continue
        if text.startswith("/"):
            command, _, rest = text.partition(" ")
            name = command.lower()
            rest = rest.strip()
            handled, should_exit, code = _handle_command(
                name,
                rest,
                client,
                state,
                renderer,
                approval_cb,
                verbose=verbose,
                json_output=json_output,
                on_event=event_cb,
                model=model,
                interactive=interactive,
                input_fn=input_fn,
            )
            if should_exit:
                return code
            if handled:
                continue
        current_sid = str(state["session_id"])
        try:
            prompt_text, paths, missing = extract_attachment_refs(text)
            if missing:
                renderer.notice("Attachment not found: " + ", ".join(missing))
            attachment_ids = None
            if paths:
                upload = client.upload_attachments(current_sid, paths)
                attachment_ids, errors = attachment_ids_from_response(upload)
                if errors:
                    renderer.notice("; ".join(errors))
                if not prompt_text and attachment_ids:
                    prompt_text = "Please review the attached file(s)."
            if not prompt_text and not attachment_ids:
                renderer.notice("Nothing to send.")
                continue
            spinner_active = interactive and not json_output and not renderer.plain
            if spinner_active:
                renderer.start_spinner("thinking…")
            try:
                tracker = session_ops.run_prompt(
                    client,
                    current_sid,
                    prompt_text,
                    renderer,
                    model=model,
                    attachment_ids=attachment_ids,
                    verbose=verbose,
                    show_user=True,
                    on_approval=approval_cb,
                    on_event=event_cb,
                )
            finally:
                renderer.stop_spinner()
            if tracker.awaiting_approval and tracker.exit_code:
                continue
        except ApiError as exc:
            renderer.error(str(exc))
            if exc.code == "session_busy":
                renderer.notice("The session is running another turn; wait or /resume later.")
            continue
        except KeyboardInterrupt:
            try:
                client.cancel_session(current_sid)
            except ApiError:
                pass
            renderer.cancelled("interrupted")
            if not interactive:
                return 130
            continue


@dataclass
class _CommandContext:
    name: str
    rest: str
    client: ParClient
    state: dict[str, Any]
    renderer: Renderer
    approval_cb: Callable[[dict[str, Any]], str]
    verbose: bool
    json_output: bool
    on_event: EventCallback
    model: str | None
    interactive: bool
    input_fn: Callable[[str], str]

    @property
    def session_id(self) -> str:
        return str(self.state.get("session_id") or "")


CommandResult = tuple[bool, bool, int]
CommandHandler = Callable[[_CommandContext], CommandResult]


def _cmd_exit(ctx: _CommandContext) -> CommandResult:
    return True, True, 0


def _cmd_help(ctx: _CommandContext) -> CommandResult:
    if ctx.rest:
        return False, False, 0
    ctx.renderer.help()
    return True, False, 0


def _cmd_sessions(ctx: _CommandContext) -> CommandResult:
    session_ops.show_sessions(ctx.client, ctx.renderer, json_output=ctx.json_output)
    return True, False, 0


def _cmd_history(ctx: _CommandContext) -> CommandResult:
    session_ops.show_history(
        ctx.client,
        ctx.session_id,
        ctx.renderer,
        json_output=ctx.json_output,
    )
    return True, False, 0


def _cmd_new(ctx: _CommandContext) -> CommandResult:
    target = ctx.rest.split()[0] if ctx.rest else session_ops.generate_session_id()
    try:
        new_sid, _snapshot, _created = session_ops.ensure_session(
            ctx.client, target, new=True, model=ctx.model
        )
        ctx.state["session_id"] = new_sid
        ctx.state["auto_approve"] = False
        if ctx.json_output:
            session_ops.print_json({"session_id": new_sid})
        else:
            ctx.renderer.status(f"session {new_sid}")
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _cmd_resume(ctx: _CommandContext) -> CommandResult:
    try:
        requested = ctx.rest.split()[0] if ctx.rest else None
        target = session_ops.choose_resume_session(
            ctx.client,
            ctx.renderer,
            requested=requested,
            interactive=ctx.interactive and not ctx.json_output,
            input_fn=ctx.input_fn,
        )
        if not target:
            ctx.renderer.notice("No sessions yet. Use /new to create one.")
            return True, False, 0
        new_sid, snapshot, _created = session_ops.ensure_session(
            ctx.client, target, model=ctx.model
        )
        ctx.state["session_id"] = new_sid
        ctx.state["auto_approve"] = False
        if ctx.json_output:
            session_ops.print_json({"session_id": new_sid})
        else:
            ctx.renderer.status(f"session {new_sid}")
            ctx.renderer.history(snapshot.get("messages") or [])
            if snapshot.get("active_turn"):
                session_ops.watch_active_turn(
                    ctx.client,
                    new_sid,
                    snapshot,
                    ctx.renderer,
                    verbose=ctx.verbose,
                    on_approval=ctx.approval_cb,
                    on_event=ctx.on_event,
                )
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _cmd_status(ctx: _CommandContext) -> CommandResult:
    sid = ctx.session_id
    try:
        runtime = ctx.client.status()
        snapshot = ctx.client.get_session(sid)
        if ctx.json_output:
            session_ops.print_json({"runtime": runtime, "session": snapshot})
        else:
            ctx.renderer.status(runtime)
            active = snapshot.get("active_turn")
            turn_id = active.get("turn_id") if isinstance(active, dict) else "-"
            approvals = snapshot.get("pending_approvals") or []
            ctx.renderer.line(ctx.renderer.bold("Session"))
            ctx.renderer.line(f"  ID:       {sid}")
            ctx.renderer.line(f"  Model:    {snapshot.get('model') or '(server default)'}")
            ctx.renderer.line(f"  Turn:     {turn_id or '-'}")
            ctx.renderer.line(f"  Approvals:{len(approvals)}")
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _cmd_cancel(ctx: _CommandContext) -> CommandResult:
    try:
        response = ctx.client.cancel_session(ctx.session_id)
        if ctx.json_output:
            session_ops.print_json(response)
        elif response.get("cancelled"):
            ctx.renderer.status("Cancelled active turn")
        else:
            ctx.renderer.status("No active turn to cancel")
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _cmd_approvals(ctx: _CommandContext) -> CommandResult:
    try:
        snapshot = ctx.client.get_session(ctx.session_id)
        approvals = snapshot.get("pending_approvals") or []
        if ctx.json_output:
            session_ops.print_json({"pending_approvals": approvals})
        else:
            ctx.renderer.pending_approvals(approvals)
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _resolve_pending(ctx: _CommandContext, approved: bool) -> CommandResult:
    sid = ctx.session_id
    try:
        parts = ctx.rest.split(maxsplit=1) if ctx.rest else []
        run_id = parts[0] if parts else None
        reason = parts[1] if len(parts) > 1 else None
        snapshot = ctx.client.get_session(sid)
        approvals = snapshot.get("pending_approvals") or []
        if not run_id:
            if not approvals:
                ctx.renderer.status("No pending approvals.")
                return True, False, 0
            if len(approvals) > 1:
                ctx.renderer.pending_approvals(approvals)
                ctx.renderer.notice("Multiple approvals pending; specify a run_id.")
                return True, False, 0
            first = approvals[0]
            run_id = str(first.get("run_id") or first.get("approval_run_id") or "")
        if not run_id:
            ctx.renderer.notice("Approval run id is missing.")
            return True, False, 0
        if not approved and not reason:
            reason = "Rejected in CLI"
        session_ops.resolve_and_watch(
            ctx.client,
            sid,
            run_id,
            approved,
            ctx.renderer,
            reason=reason,
            verbose=ctx.verbose,
            on_approval=ctx.approval_cb,
            on_event=ctx.on_event,
            auto_approve=bool(ctx.state.get("auto_approve")),
        )
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def _cmd_approve(ctx: _CommandContext) -> CommandResult:
    return _resolve_pending(ctx, True)


def _cmd_reject(ctx: _CommandContext) -> CommandResult:
    return _resolve_pending(ctx, False)


def _cmd_model(ctx: _CommandContext) -> CommandResult:
    sid = ctx.session_id
    try:
        if not ctx.rest:
            snapshot = ctx.client.get_session(sid)
            if ctx.json_output:
                session_ops.print_json({"model": snapshot.get("model")})
            else:
                ctx.renderer.line(
                    f"Model: {snapshot.get('model') or '(server default)'}"
                )
            return True, False, 0
        target = ctx.rest.split()[0]
        if target == "-l" or target == "--list":
            picked = picker.pick_model(
                ctx.client,
                ctx.renderer,
                current=str(ctx.state.get("model") or ""),
                input_fn=ctx.input_fn,
            )
            if picked is picker.CANCEL:
                ctx.renderer.notice("No models listed by the server.")
                return True, False, 0
            name = str(picked.get("id") or picked.get("name") or "")
            if not name:
                ctx.renderer.notice("Model list did not include ids.")
                return True, False, 0
            ctx.client.patch_session(sid, model=name)
            if ctx.json_output:
                session_ops.print_json({"model": name})
            else:
                ctx.renderer.status(f"model {name}")
            return True, False, 0
        snapshot = ctx.client.patch_session(sid, model=target)
        if ctx.json_output:
            session_ops.print_json({"model": snapshot.get("model") or target})
        else:
            ctx.renderer.status(f"model {snapshot.get('model') or target}")
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


COMMAND_HANDLERS: dict[str, CommandHandler] = {
    "/exit": _cmd_exit,
    "/quit": _cmd_exit,
    "/help": _cmd_help,
    "/sessions": _cmd_sessions,
    "/history": _cmd_history,
    "/new": _cmd_new,
    "/resume": _cmd_resume,
    "/status": _cmd_status,
    "/cancel": _cmd_cancel,
    "/approvals": _cmd_approvals,
    "/approve": _cmd_approve,
    "/reject": _cmd_reject,
    "/model": _cmd_model,
}
slash_commands.register(COMMAND_HANDLERS)


def _handle_command(
    name: str,
    rest: str,
    client: ParClient,
    state: dict[str, Any],
    renderer: Renderer,
    approval_cb,
    *,
    verbose: bool,
    json_output: bool,
    on_event: EventCallback,
    model: str | None,
    interactive: bool,
    input_fn: Callable[[str], str],
) -> CommandResult:
    handler = COMMAND_HANDLERS.get(name)
    if handler is None:
        return False, False, 0
    ctx = _CommandContext(
        name=name,
        rest=rest,
        client=client,
        state=state,
        renderer=renderer,
        approval_cb=approval_cb,
        verbose=verbose,
        json_output=json_output,
        on_event=on_event,
        model=model,
        interactive=interactive,
        input_fn=input_fn,
    )
    return handler(ctx)

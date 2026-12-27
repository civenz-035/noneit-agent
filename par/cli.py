"""Argument parser and entry point for the `par` CLI."""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from collections.abc import Sequence
from typing import Any, Callable

from par import __version__
from par import sessions as session_ops
from par.approvals import (
    DECISION_ALWAYS,
    DECISION_PENDING,
    pending_hint,
    prompt_for_approval,
)
from par.attach import (
    attach_session,
    attachment_ids_from_response,
    extract_attachment_refs,
)
from par.chat import run_chat
from par.client import ApiError, ParClient
from par.config import ConfigError, load_config
from par.render import Renderer
from par.term_io import configure_utf8_streams


def _add_common(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    default = argparse.SUPPRESS if suppress else None
    parser.add_argument("--url", default=default, help="Server URL (or PAR_URL)")
    parser.add_argument("--token", default=default, help="API token (or PAR_API_TOKEN)")
    parser.add_argument("--model", default=default, help="Model name (or PAR_MODEL)")
    parser.add_argument("--session", default=default, help="Shared session id")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS if suppress else False,
                        help="Machine-readable JSON output")
    parser.add_argument("--plain", action="store_true", default=argparse.SUPPRESS if suppress else False,
                        help="Disable ANSI colour")
    parser.add_argument("-v", "--verbose", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="Show full tool output and extra status")


def _add_chat_options(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    parser.add_argument(
        "--new",
        nargs="?",
        const="",
        default=argparse.SUPPRESS if suppress else None,
        help="Start a new session (optionally with a session id)",
    )
    parser.add_argument(
        "--resume",
        nargs="?",
        const="",
        default=argparse.SUPPRESS if suppress else None,
        help="Resume a session, or pick one when no id is given",
    )
    parser.add_argument(
        "--no-tui",
        dest="no_tui",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="Use the plain-line REPL instead of the full-screen TUI",
    )
    parser.add_argument(
        "--legacy-repl",
        dest="no_tui",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="Alias for --no-tui",
    )


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    _add_common(common, suppress=True)

    parser = argparse.ArgumentParser(
        prog="par",
        description="NoneIT Agent Runtime CLI: shared sessions with live streaming.",
    )
    parser.add_argument("--version", action="version", version=f"par {__version__}")
    _add_common(parser, suppress=False)
    _add_chat_options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command")

    send = sub.add_parser(
        "send",
        aliases=["run"],
        parents=[common],
        help="Send one message and stream the answer",
    )
    send.add_argument("prompt", nargs="*", help="Message text (reads stdin when empty)")
    send.add_argument(
        "--new",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Create a new session",
    )

    chat = sub.add_parser("chat", parents=[common], help="Open the interactive REPL")
    _add_chat_options(chat, suppress=True)

    attach = sub.add_parser("attach", parents=[common], help="Follow a shared session live")
    attach.add_argument("session_id", nargs="?", help="Session id (or use --session)")
    attach.add_argument("--after", type=int, default=None, help="Replay after this event id")
    attach.add_argument("--no-follow", action="store_true", help="Replay and exit")
    attach.add_argument("--history", action="store_true", help="Show history before following")

    sub.add_parser("sessions", parents=[common], help="List shared sessions")
    sub.add_parser("status", parents=[common], help="Show runtime status")

    approve = sub.add_parser("approve", parents=[common], help="Resolve a pending approval")
    approve.add_argument("run_id", nargs="?", help="Approval run id")
    approve.add_argument("--reject", action="store_true", help="Reject instead of approve")
    approve.add_argument("--reason", default=None, help="Optional approval reason")
    return parser


def _json_printer() -> Callable[[dict[str, Any]], None]:
    def on_event(envelope: dict[str, Any]) -> None:
        print(json.dumps(envelope, ensure_ascii=False), flush=True)

    return on_event


def _approval_callback(
    client: ParClient,
    session_id: str,
    renderer: Renderer,
    *,
    json_output: bool,
):
    state = {"always": False}

    def on_approval(payload: dict[str, Any]) -> str:
        decision = prompt_for_approval(
            payload,
            auto_approve=state["always"],
            output=sys.stderr if json_output else sys.stdout,
        )
        if decision == DECISION_ALWAYS:
            state["always"] = True
        if decision == DECISION_PENDING:
            renderer.notice(pending_hint(session_id, payload))
        return decision

    return on_approval


def _should_launch_tui(
    args: argparse.Namespace, *, json_output: bool, plain: bool
) -> bool:
    if json_output or plain:
        return False
    if bool(getattr(args, "no_tui", False)):
        return False
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return False
    try:
        import textual  # noqa: F401
    except ImportError:
        return False
    return True


def _run_tui_command(
    client: ParClient,
    config: Any,
    args: argparse.Namespace,
    renderer: Renderer,
) -> int:
    from par.tui.app import run_tui

    try:
        session_id = getattr(args, "session", None)
        if session_id:
            sid, _snapshot, _created = session_ops.ensure_session(
                client, session_id, model=config.model
            )
        else:
            sessions = client.list_sessions()
            if sessions:
                first = sessions[0]
                sid = str(first.get("session_id") or first.get("id") or "")
            else:
                sid, _snapshot, _created = session_ops.ensure_session(
                    client,
                    session_ops.generate_session_id(),
                    new=True,
                    model=config.model,
                )
    except ApiError as exc:
        renderer.error(str(exc))
        return 1
    return run_tui(client, sid, model=config.model, server_url=config.url)


def _run_send(
    client: ParClient,
    args: argparse.Namespace,
    renderer: Renderer,
    model: str | None,
) -> int:
    json_output = bool(getattr(args, "json", False))
    verbose = bool(getattr(args, "verbose", False))
    prompt_text = " ".join(getattr(args, "prompt", []) or []).strip()
    if not prompt_text and not sys.stdin.isatty():
        prompt_text = sys.stdin.read().strip()
    if not prompt_text:
        renderer.error('Missing prompt. Usage: par send [--session ID] "message"')
        return 2

    requested_session = getattr(args, "session", None)
    make_new = bool(getattr(args, "new", False))
    try:
        if make_new and requested_session:
            sid, _snapshot, created = session_ops.ensure_session(
                client, requested_session, new=True, model=model
            )
        elif requested_session:
            sid, _snapshot, created = session_ops.ensure_session(
                client, requested_session, model=model
            )
        else:
            sid, _snapshot, created = session_ops.ensure_session(
                client, None, new=True, model=model
            )
        if created and not requested_session:
            print(f"session: {sid}", file=sys.stderr)

        cleaned, paths, missing = extract_attachment_refs(prompt_text)
        if missing:
            renderer.notice("Attachment not found: " + ", ".join(missing))
        attachment_ids: list[str] | None = None
        if paths:
            upload = client.upload_attachments(sid, paths)
            attachment_ids, errors = attachment_ids_from_response(upload)
            if errors:
                renderer.notice("; ".join(errors))
            if not cleaned and attachment_ids:
                cleaned = "Please review the attached file(s)."
        prompt_text = cleaned or prompt_text
        if not prompt_text and not attachment_ids:
            renderer.notice("Nothing to send.")
            return 2

        on_event = _json_printer() if json_output else None
        approval_cb = _approval_callback(
            client, sid, renderer, json_output=json_output
        )
        tracker = session_ops.run_prompt(
            client,
            sid,
            prompt_text,
            renderer,
            model=model,
            attachment_ids=attachment_ids,
            verbose=verbose,
            show_user=True,
            on_approval=approval_cb,
            on_event=on_event,
        )
        return tracker.exit_code
    except KeyboardInterrupt:
        with contextlib.suppress(ApiError, OSError):
            client.cancel_session(sid)  # type: ignore[possibly-undefined]
        renderer.cancelled("interrupted")
        return 130


def _run_approve(
    client: ParClient,
    args: argparse.Namespace,
    renderer: Renderer,
    model: str | None,
) -> int:
    json_output = bool(getattr(args, "json", False))
    verbose = bool(getattr(args, "verbose", False))
    session_id = getattr(args, "session", None)
    run_id = getattr(args, "run_id", None)
    try:
        if session_id:
            snapshot = client.get_session(session_id)
            approvals = snapshot.get("pending_approvals") or []
        else:
            status = client.status()
            approvals = status.get("pending_approvals") or []
        if run_id and not session_id:
            for item in approvals:
                if not isinstance(item, dict):
                    continue
                if str(item.get("run_id") or item.get("approval_run_id") or "") == str(run_id):
                    found = item.get("session_id")
                    if found:
                        session_id = str(found)
                    break
        if not session_id:
            renderer.error("Session id is required (use --session or provide a listed run id).")
            return 2
        if not run_id:
            if not approvals:
                renderer.pending_approvals([])
                return 1
            if len(approvals) > 1:
                renderer.pending_approvals(approvals)
                renderer.error("Multiple approvals pending; specify a run_id.")
                return 2
            first = approvals[0]
            run_id = str(first.get("run_id") or first.get("approval_run_id") or "")
        if not run_id:
            renderer.error("Approval run id is missing.")
            return 2
        approved = not bool(getattr(args, "reject", False))
        reason = getattr(args, "reason", None)
        if not approved and not reason:
            reason = "Rejected from CLI"
        on_event = _json_printer() if json_output else None
        approval_cb = _approval_callback(
            client, str(session_id), renderer, json_output=json_output
        )
        tracker = session_ops.resolve_and_watch(
            client,
            str(session_id),
            str(run_id),
            approved,
            renderer,
            reason=reason,
            verbose=verbose,
            on_approval=approval_cb,
            on_event=on_event,
        )
        return tracker.exit_code if tracker is not None else 0
    except KeyboardInterrupt:
        with contextlib.suppress(ApiError, OSError):
            client.cancel_session(str(session_id))
        renderer.cancelled("interrupted")
        return 130


def _run_attach(
    client: ParClient,
    args: argparse.Namespace,
    renderer: Renderer,
) -> int:
    json_output = bool(getattr(args, "json", False))
    session_id = getattr(args, "session_id", None) or getattr(args, "session", None)
    if not session_id:
        renderer.error("Session id is required. Usage: par attach <session-id>")
        return 2
    on_event = _json_printer() if json_output else None
    return attach_session(
        client,
        str(session_id),
        renderer,
        after=getattr(args, "after", None),
        follow=not bool(getattr(args, "no_follow", False)),
        verbose=bool(getattr(args, "verbose", False)),
        quiet=json_output,
        show_history=bool(getattr(args, "history", False)),
        on_event=on_event,
    )


def main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_streams()
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else (0 if code == 0 else 2)

    try:
        config = load_config(
            url=getattr(args, "url", None),
            token=getattr(args, "token", None),
            model=getattr(args, "model", None),
        )
    except ConfigError as exc:
        print(f"par: {exc}", file=sys.stderr)
        return 2

    json_output = bool(getattr(args, "json", False))
    plain_flag = bool(getattr(args, "plain", False))
    if json_output:
        renderer = Renderer(stream=sys.stderr, plain=True)
    else:
        renderer = Renderer(plain=True if plain_flag else None)

    client = ParClient(config.url, config.token)
    command = args.command or "chat"
    try:
        if command in ("send", "run"):
            return _run_send(client, args, renderer, config.model)
        if command == "sessions":
            return session_ops.show_sessions(
                client, renderer, json_output=json_output
            )
        if command == "status":
            return session_ops.show_status(
                client, renderer, json_output=json_output
            )
        if command == "attach":
            return _run_attach(client, args, renderer)
        if command == "approve":
            return _run_approve(client, args, renderer, config.model)
        if command == "chat":
            if _should_launch_tui(args, json_output=json_output, plain=plain_flag):
                return _run_tui_command(client, config, args, renderer)
            return run_chat(
                client,
                renderer,
                server_url=config.url,
                session_id=getattr(args, "session", None),
                new_session=getattr(args, "new", None),
                resume=getattr(args, "resume", None),
                model=config.model,
                verbose=bool(getattr(args, "verbose", False)),
                json_output=json_output,
                on_event=_json_printer() if json_output else None,
            )
        parser.print_help()
        return 2
    except ApiError as exc:
        Renderer(stream=sys.stderr, plain=True).error(str(exc))
        return 1
    except KeyboardInterrupt:
        Renderer(stream=sys.stderr, plain=True).cancelled("interrupted")
        return 130
    except BrokenPipeError:
        with contextlib.suppress(OSError):
            sys.stdout.close()
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())

"""Command-line entry point for `par`."""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from par import __version__
from par.client import ParAPIError, ParClient, is_fatal_status
from par.config import resolve_base_url, resolve_model, resolve_token
from par.renderer import Renderer
from par.repl import Repl

EXAMPLES = """Examples:
  par                              start a fresh session and chat interactively
  par --resume                     attach to the most recent existing session
  par --resume par-1a2b3c4d        resume a specific session (streams history + live)
  par --session work:main          attach to (or create) a named session
  par sessions --json              list shared sessions as JSON
  par status                       show server status
  par send --session par-1a2b3c4d "สรุปงานค้างให้หน่อย"   one-shot streaming turn
  par send --json "hello"          one-shot turn with NDJSON event output

Environment:
  PAR_URL / PA_URL                 base URL of the Personal Agent server
  PAR_TOKEN / PAR_API_TOKEN / PA_TOKEN   bearer token (or ~/.config/par/token)
  PAR_MODEL                        default model override
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="par",
        description="Interactive thin client for the Personal Agent Shared API.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["sessions", "status", "send"],
        help="optional non-interactive command (default: interactive REPL)",
    )
    parser.add_argument("prompt", nargs="*", help="prompt text for `send`")
    parser.add_argument("--url", help="server base URL (overrides PAR_URL)")
    parser.add_argument("--token", help="bearer token (overrides env/token file)")
    parser.add_argument("--session", help="attach to or create this session id")
    parser.add_argument(
        "--resume",
        nargs="?",
        const="",
        default=None,
        metavar="SESSION_ID",
        help="resume a session (omit id to pick the most recent)",
    )
    parser.add_argument("--new", action="store_true", help="force a brand-new session")
    parser.add_argument("--model", help="model override for this run")
    parser.add_argument("--max-steps", type=int, default=8, help="max agent steps")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--style",
        choices=["auto", "inline", "status"],
        default=None,
        help=(
            "layout: auto (status bar on a TTY), inline, or status "
            "(overrides PAR_STYLE; 'send' defaults to inline)"
        ),
    )
    parser.add_argument("--version", action="version", version=f"par {__version__}")
    return parser


def _cmd_sessions(client: ParClient, as_json: bool) -> int:
    data = client.list_sessions()
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    sessions = data.get("sessions") or []
    if not sessions:
        print("No sessions.")
        return 0
    for item in sessions:
        active = " active" if item.get("active") else ""
        preview = (item.get("preview") or "").replace("\n", " ")[:80]
        print(
            f"{item.get('session_id')} [{item.get('origin', 'web')}] "
            f"msgs={item.get('message_count', 0)}{active} "
            f"updated={item.get('updated_at') or ''}  {preview}"
        )
    return 0


def _cmd_status(client: ParClient, as_json: bool) -> int:
    data = client.status()
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print(f"status: {data.get('status')}")
    print(f"app: {data.get('app')} env={data.get('env')}")
    print(f"model: {data.get('model')} provider={data.get('provider')}")
    turns = data.get("active_turns") or []
    print(f"active turns: {len(turns)}")
    for turn in turns:
        print(
            f"  {turn.get('session_id')} run={turn.get('run_id')} "
            f"source={turn.get('source')} started={turn.get('started_at')}"
        )
    print(f"pending approvals: {data.get('pending_approvals', 0)}")
    return 0


def _cmd_send(client: ParClient, args: argparse.Namespace) -> int:
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("Error: send requires a prompt", file=sys.stderr)
        return 2
    model = resolve_model(args.model)
    session_id = args.session or f"par-{uuid4().hex[:12]}"
    snapshot = client.get_session(session_id)
    if not snapshot.get("exists") and not snapshot.get("messages") and not snapshot.get("active_turn"):
        snapshot = client.create_session(session_id, model=model)
    after = int(snapshot.get("last_event_id") or 0)
    client_id = f"par-{uuid4().hex[:8]}"
    payload: Dict[str, Any] = {
        "prompt": prompt,
        "max_steps": args.max_steps,
        "client_id": client_id,
        "message_id": f"msg_{uuid4().hex}",
    }
    if model:
        payload["model"] = model
    try:
        sent = client.post_message(session_id, payload)
    except ParAPIError as exc:
        if exc.is_busy:
            turn = exc.active_turn or {}
            print(
                "Error: session is busy"
                + (f" (run={turn.get('run_id')}, source={turn.get('source')})" if turn else ""),
                file=sys.stderr,
            )
            return 1
        raise

    turn_id = sent.get("turn_id")
    run_id = sent.get("run_id")
    # One-shot send defaults to inline (no live bar), but an explicit
    # --style status is honored: Renderer degrades to inline off a TTY.
    renderer = Renderer(
        json_mode=args.json,
        style=args.style or "inline",
        max_steps=args.max_steps,
    )
    last_event_id = after
    try:
        reconnect_backoff = 0.5
        while True:
            stream = client.iter_sse(session_id, after=last_event_id)
            try:
                for frame in stream:
                    event = frame.data
                    if not isinstance(event, dict):
                        continue
                    if frame.event_id is not None:
                        last_event_id = frame.event_id
                    belongs = (
                        event.get("turn_id") == turn_id
                        or (event.get("data") or {}).get("run_id") == run_id
                    )
                    if not belongs:
                        continue
                    renderer.render_event(event, own_client_id=client_id)
                    name = event.get("event")
                    if name == "turn_complete":
                        return 0
                    if name == "turn_cancelled":
                        return 130
                    if name == "turn_error":
                        return 1
            except ParAPIError as exc:
                if is_fatal_status(exc.status):
                    raise
            finally:
                try:
                    stream.close()
                except Exception:
                    pass
            time.sleep(reconnect_backoff)
            reconnect_backoff = min(reconnect_backoff * 2, 5.0)
    except KeyboardInterrupt:
        try:
            client.cancel(session_id)
        except ParAPIError:
            pass
        print("\n[cancelled]", file=sys.stderr)
        return 130
    finally:
        renderer.close()


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    if hasattr(parser, "parse_intermixed_args"):
        args = parser.parse_intermixed_args(argv)
    else:
        args = parser.parse_args(argv)
    if args.command == "send" and not args.prompt:
        parser.error("send requires a prompt")
    if args.resume is not None and args.new:
        parser.error("--resume and --new cannot be used together")
    if args.resume is not None and args.session:
        parser.error("--resume and --session cannot be used together")

    client = ParClient(
        base_url=resolve_base_url(args.url),
        token=resolve_token(args.token),
    )
    try:
        if args.command == "sessions":
            return _cmd_sessions(client, args.json)
        if args.command == "status":
            return _cmd_status(client, args.json)
        if args.command == "send":
            return _cmd_send(client, args)
        renderer = Renderer(json_mode=args.json, style=args.style, max_steps=args.max_steps)
        repl = Repl(
            client,
            renderer,
            session_id=args.session,
            resume=args.resume,
            model=resolve_model(args.model),
            max_steps=args.max_steps,
            force_new=args.new,
        )
        return repl.run()
    except ParAPIError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

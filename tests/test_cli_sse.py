"""Tests for par SSE parsing, reconnect, and end-to-end CLI commands."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from par.cli import main
from par.client import ApiError, ParClient, parse_sse_frame, parse_sse_text


def _sse(event: str, data: dict[str, Any], event_id: int | None = None) -> str:
    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append("data: " + json.dumps(data, ensure_ascii=False))
    return "\n".join(lines) + "\n\n"


# ---------------------------------------------------------------------------
# SSE parser and reconnect tests


def test_parse_sse_frame_multiline_and_envelope():
    frame = parse_sse_frame(
        'id: 7\nevent: token\ndata: {"event":"token","event_id":7,"data":{"text":"hi"}}'
    )
    assert frame == {"event": "token", "event_id": 7, "data": {"text": "hi"}}
    legacy = parse_sse_frame('event: note\ndata: line one\ndata: line two\n')
    assert legacy == {"event": "note", "id": None, "data": "line one\nline two"}
    frames = parse_sse_text(_sse("token", {"text": "a"}, 1) + _sse("end", {}, 2))
    assert [item["event"] for item in frames] == ["token", "end"]


class _SSEHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        state = self.server.state  # type: ignore[attr-defined]
        parsed = urlsplit(self.path)
        state["requests"].append(
            {
                "path": parsed.path,
                "query": parse_qs(parsed.query),
                "last_event_id": self.headers.get("Last-Event-ID"),
            }
        )
        if state.get("unauthorized"):
            body = json.dumps({"detail": "nope"}).encode()
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        attempt = len(state["requests"])
        if state.get("fail_5xx_once") and attempt == 1:
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if attempt == 1:
            self.wfile.write(_sse("token", {"event": "token", "event_id": 1, "data": {"text": "first"}}, 1).encode())
        else:
            last = self.headers.get("Last-Event-ID")
            self.wfile.write(
                _sse(
                    "token",
                    {"event": "token", "event_id": 2, "data": {"text": f"after-{last}"}},
                    2,
                ).encode()
            )
            self.wfile.write(
                _sse(
                    "turn_complete",
                    {"event": "turn_complete", "event_id": 3, "data": {"answer": "done"}},
                    3,
                ).encode()
            )
            self.wfile.write(_sse("end", {"event": "end", "event_id": 4, "data": {}}, 4).encode())
        self.wfile.flush()
        self.close_connection = True


def _start_server(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    state: dict[str, Any] = {"requests": []}
    server.state = state  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return server, state, base


def test_iter_events_reconnects_with_last_event_id():
    server, state, base = _start_server(_SSEHandler)
    try:
        client = ParClient(base)
        frames = list(
            client.iter_events(
                "s1",
                after=0,
                follow=True,
                sleep=lambda _: None,
                backoff_base=0,
                max_retries=2,
            )
        )
        client.close()
    finally:
        server.shutdown()
        server.server_close()
    assert [frame["event"] for frame in frames] == ["token", "token", "turn_complete"]
    assert frames[0]["data"]["text"] == "first"
    assert frames[1]["data"]["text"] == "after-1"
    assert frames[2]["data"]["answer"] == "done"
    assert len(state["requests"]) == 2
    assert state["requests"][0]["query"] == {"after": ["0"], "follow": ["true"]}
    assert state["requests"][1]["last_event_id"] == "1"
    assert state["requests"][1]["query"] == {"after": ["1"], "follow": ["true"]}


def test_iter_events_retries_5xx_and_stops_on_401():
    server, state, base = _start_server(_SSEHandler)
    state["fail_5xx_once"] = True
    try:
        client = ParClient(base)
        frames = list(
            client.iter_events("s1", after=0, follow=True, sleep=lambda _: None, max_retries=2)
        )
        client.close()
        assert frames[0]["event"] == "token"
        assert len(state["requests"]) == 2

        state["unauthorized"] = True
        client = ParClient(base, token="bad")
        with pytest.raises(ApiError) as excinfo:
            list(client.iter_events("s1", after=0, follow=True, sleep=lambda _: None))
        client.close()
        assert excinfo.value.status == 401
        assert "rejected the token" in str(excinfo.value)
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# End-to-end CLI stub server


def _send_json(handler: BaseHTTPRequestHandler, status: int, payload: Any) -> None:
    body = json.dumps(payload).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class _RuntimeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _state(self):
        return self.server.state  # type: ignore[attr-defined]

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode() or "{}")

    def _add_event(self, sid: str, turn_id: str, event: str, data: dict[str, Any]) -> None:
        state = self._state()
        events = state["events"].setdefault(sid, [])
        eid = len(events) + 1
        events.append(
            {
                "event_id": eid,
                "event": event,
                "session_id": sid,
                "turn_id": turn_id,
                "data": data,
            }
        )

    def _snapshot(self, sid: str) -> dict[str, Any]:
        state = self._state()
        session = state["sessions"][sid]
        events = state["events"].get(sid, [])
        pending = [
            item
            for item in state["pending"]
            if item.get("session_id") == sid
        ]
        return {
            "session_id": sid,
            "exists": True,
            "model": session.get("model"),
            "messages": session["messages"],
            "last_event_id": events[-1]["event_id"] if events else 0,
            "active_turn": None,
            "pending_approvals": pending,
        }

    def _all_pending(self) -> list[dict[str, Any]]:
        return list(self._state()["pending"])

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        state = self._state()
        if path == "/api/shared/status":
            _send_json(
                self,
                200,
                {
                    "app": "Stub Agent",
                    "env": "test",
                    "model": "stub-model",
                    "active_turns": {},
                    "pending_approvals": self._all_pending(),
                },
            )
            return
        if path == "/api/shared/sessions":
            sessions = []
            for sid, item in state["sessions"].items():
                sessions.append(
                    {
                        "session_id": sid,
                        "origin": "cli",
                        "message_count": len(item["messages"]),
                        "updated_at": "2026-12-26T00:00:00Z",
                        "active_turn": None,
                    }
                )
            _send_json(self, 200, {"sessions": sessions, "count": len(sessions)})
            return
        if path == "/api/commands":
            _send_json(self, 200, {"commands": [{"name": "clear", "description": "clear"}]})
            return
        if path.startswith("/api/shared/sessions/"):
            rest = path[len("/api/shared/sessions/") :]
            if rest.endswith("/events"):
                sid = unquote(rest[: -len("/events")].rstrip("/"))
                after = int((query.get("after") or ["0"])[0])
                events = state["events"].get(sid, [])
                body = "".join(
                    _sse(
                        item["event"],
                        {
                            "event": item["event"],
                            "event_id": item["event_id"],
                            "session_id": item["session_id"],
                            "turn_id": item["turn_id"],
                            "data": item["data"],
                        },
                        item["event_id"],
                    )
                    for item in events
                    if item["event_id"] > after
                )
                body += _sse("end", {}, None)
                raw = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            sid = unquote(rest)
            if sid not in state["sessions"]:
                _send_json(self, 404, {"detail": f"Session '{sid}' not found"})
                return
            _send_json(self, 200, self._snapshot(sid))
            return
        _send_json(self, 404, {"detail": "not found"})

    def do_POST(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        state = self._state()
        body = self._read_json()
        if path == "/api/shared/sessions":
            sid = body.get("session_id") or "auto-session"
            if sid not in state["sessions"]:
                state["sessions"][sid] = {
                    "messages": [],
                    "model": body.get("model") or "stub-model",
                }
                state["events"].setdefault(sid, [])
            _send_json(self, 201, self._snapshot(sid))
            return
        if path.startswith("/api/shared/sessions/"):
            rest = path[len("/api/shared/sessions/") :]
            if rest.endswith("/messages"):
                sid = unquote(rest[: -len("/messages")].rstrip("/"))
                prompt = body.get("prompt", "")
                state["last_prompt"] = prompt
                session = state["sessions"][sid]
                session["messages"].append({"role": "user", "content": prompt})
                turn_id = f"turn_{len(session['messages'])}"
                self._add_event(sid, turn_id, "user_message", {"content": prompt})
                if "approve me" in prompt:
                    run_id = "run_approval_1"
                    calls = [{"name": "delete_file", "arguments": {"path": "x"}}]
                    self._add_event(
                        sid,
                        turn_id,
                        "approval_required",
                        {
                            "run_id": run_id,
                            "current_step": 1,
                            "max_steps": 5,
                            "pending_tool_calls": calls,
                        },
                    )
                    self._add_event(
                        sid,
                        turn_id,
                        "turn_complete",
                        {
                            "answer": "Waiting for approval",
                            "stop_reason": "awaiting_approval",
                            "awaiting_approval": True,
                            "model": "stub-model",
                            "total_steps": 1,
                            "usage": {"total_tokens": 5},
                        },
                    )
                    state["pending"].append(
                        {
                            "run_id": run_id,
                            "session_id": sid,
                            "pending_tool_calls": calls,
                        }
                    )
                else:
                    self._add_event(
                        sid,
                        turn_id,
                        "tool_start",
                        {"name": "echo", "arguments": {"text": prompt}, "step": 1},
                    )
                    self._add_event(
                        sid,
                        turn_id,
                        "tool_end",
                        {"name": "echo", "is_error": False, "output": "ok"},
                    )
                    self._add_event(sid, turn_id, "token", {"text": "hello "})
                    self._add_event(sid, turn_id, "token", {"text": "from stub"})
                    self._add_event(
                        sid,
                        turn_id,
                        "turn_complete",
                        {
                            "answer": "hello from stub",
                            "stop_reason": "complete",
                            "model": "stub-model",
                            "total_steps": 1,
                            "usage": {"total_tokens": 12},
                        },
                    )
                    session["messages"].append(
                        {"role": "assistant", "content": "hello from stub"}
                    )
                _send_json(
                    self,
                    202,
                    {"session_id": sid, "turn_id": turn_id, "run_id": "run_1"},
                )
                return
            if "/approvals/" in rest:
                sid_part, run_id = rest.split("/approvals/", 1)
                sid = unquote(sid_part)
                run_id = unquote(run_id)
                state["pending"] = [
                    item for item in state["pending"] if item.get("run_id") != run_id
                ]
                approved = bool(body.get("approved"))
                turn_id = f"turn_approval_{len(state['events'].get(sid, []))}"
                self._add_event(
                    sid,
                    turn_id,
                    "approval_resolved",
                    {
                        "approval_run_id": run_id,
                        "approved": approved,
                        "reason": body.get("reason"),
                    },
                )
                answer = "approved done" if approved else "rejected done"
                self._add_event(sid, turn_id, "token", {"text": answer})
                self._add_event(
                    sid,
                    turn_id,
                    "turn_complete",
                    {
                        "answer": answer,
                        "stop_reason": "complete",
                        "model": "stub-model",
                        "total_steps": 2,
                        "usage": {"total_tokens": 7},
                    },
                )
                state["sessions"][sid]["messages"].append(
                    {"role": "assistant", "content": answer}
                )
                _send_json(
                    self,
                    202,
                    {"session_id": sid, "turn_id": turn_id, "run_id": "run_after"},
                )
                return
            if rest.endswith("/cancel"):
                sid = unquote(rest[: -len("/cancel")].rstrip("/"))
                _send_json(self, 200, {"session_id": sid, "cancelled": False})
                return
        _send_json(self, 404, {"detail": "not found"})

    def do_PATCH(self):
        parsed = urlsplit(self.path)
        rest = parsed.path[len("/api/shared/sessions/") :]
        sid = unquote(rest)
        body = self._read_json()
        state = self._state()
        if sid not in state["sessions"]:
            _send_json(self, 404, {"detail": "not found"})
            return
        if "model" in body and body["model"] is not None:
            state["sessions"][sid]["model"] = body["model"]
        _send_json(self, 200, self._snapshot(sid))


def _start_runtime():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RuntimeHandler)
    state: dict[str, Any] = {
        "sessions": {},
        "events": {},
        "pending": [],
        "last_prompt": None,
    }
    server.state = state  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return server, state, base


def test_cli_sessions_send_attach_status_and_json(capsys):
    server, state, base = _start_runtime()
    try:
        assert main(["--url", base, "--plain", "sessions"]) == 0
        assert "No sessions yet." in capsys.readouterr().out

        assert main(["--url", base, "--plain", "--session", "s1", "send", "hello"]) == 0
        out = capsys.readouterr().out
        assert "You: hello" in out
        assert "→ echo" in out
        assert "← echo ok · ok" in out
        assert "hello from stub" in out
        assert "— stub-model · 1 step · 12 tokens" in out
        assert state["last_prompt"] == "hello"

        assert main(["--url", base, "--plain", "sessions"]) == 0
        table = capsys.readouterr().out
        assert "s1" in table
        assert "cli" in table

        assert main(["--url", base, "--plain", "attach", "s1", "--no-follow", "--after", "0"]) == 0
        attached = capsys.readouterr().out
        assert "Attached to session s1" in attached
        assert "hello from stub" in attached

        assert main(["--url", base, "--json", "send", "--session", "s1", "json please"]) == 0
        json_out = capsys.readouterr().out.strip().splitlines()
        parsed = [json.loads(line) for line in json_out]
        assert parsed
        assert any(item["event"] == "token" for item in parsed)
        assert parsed[-1]["event"] == "turn_complete"

        assert main(["--url", base, "--plain", "status"]) == 0
        status = capsys.readouterr().out
        assert "Stub Agent" in status
        assert "Active turns: 0" in status
    finally:
        server.shutdown()
        server.server_close()


def test_cli_approval_flow_pending_then_approve(capsys):
    server, state, base = _start_runtime()
    try:
        # Non-interactive pending approval returns exit code 1 with a hint.
        assert main(["--url", base, "--plain", "--session", "ap", "send", "approve me"]) == 1
        pending = capsys.readouterr()
        assert "Approval required · run run_approval_1" in pending.out
        assert "delete_file" in pending.out
        assert "Approval needed for run_approval_1" in pending.err + pending.out

        assert main(["--url", base, "--plain", "approve", "--session", "ap", "run_approval_1"]) == 0
        approved = capsys.readouterr().out
        assert "Approval approved" in approved
        assert "approved done" in approved
        assert state["pending"] == []

        assert main(["--url", base, "--plain", "--session", "ap", "send", "approve me"]) == 1
        capsys.readouterr()
        assert main(["--url", base, "--plain", "approve", "--session", "ap", "run_approval_1", "--reject", "--reason", "no"]) == 0
        rejected = capsys.readouterr().out
        assert "Approval rejected" in rejected
        assert "rejected done" in rejected
    finally:
        server.shutdown()
        server.server_close()


def test_cli_repl_session_and_errors(capsys, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    server, state, base = _start_runtime()
    try:
        assert main(["--url", base, "--plain", "--session", "s1", "send", "hello"]) == 0
        capsys.readouterr()

        # Piped REPL input: /history, /model, /approvals, /help, /exit.
        monkeypatch.setattr(
            "sys.stdin",
            StringIO("/history\n/model next-model\n/approvals\n/help\n/exit\n"),
        )
        assert main(["--url", base, "--plain", "--session", "s1"]) == 0
        repl = capsys.readouterr().out
        assert "You: hello" in repl
        assert "hello from stub" in repl
        assert "model next-model" in repl
        assert "No pending approvals." in repl
        assert "par commands" in repl
        assert state["sessions"]["s1"]["model"] == "next-model"

        # Attachment upload + @file cleanup is exercised against a tiny stub endpoint.
        file_path = tmp_path / "note.txt"
        file_path.write_text("hello file", encoding="utf-8")
        from par.attach import extract_attachment_refs

        cleaned, files, missing = extract_attachment_refs(
            f"read @{file_path.name} please", cwd=tmp_path
        )
        assert cleaned == "read please"
        assert files == [file_path.resolve()]
        assert missing == []

        # Unknown host returns a clear error and non-zero status.
        assert main(["--url", "http://127.0.0.1:9", "--plain", "sessions"]) == 1
        error = capsys.readouterr().err
        assert "Cannot reach the server" in error
    finally:
        server.shutdown()
        server.server_close()

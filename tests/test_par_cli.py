"""Unit tests for the `par` CLI: config, SSE client, renderer, REPL, send."""
from __future__ import annotations

import io
import json
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request

import pytest

from par.client import ParAPIError, ParClient, SSEFrame
from par.cli import _cmd_send, build_parser
from par.config import resolve_base_url, resolve_model, resolve_token
from par.renderer import Renderer
from par.repl import Repl


class FakeResponse:
    def __init__(self, chunks: List[bytes]) -> None:
        self.chunks = list(chunks)
        self.closed = False

    def read(self, size: int = 1024) -> bytes:
        if not self.chunks:
            return b""
        return self.chunks.pop(0)

    def close(self) -> None:
        self.closed = True


def _frames(*events: Dict[str, Any]) -> List[bytes]:
    raw = b""
    for event in events:
        raw += (
            f"id: {event['event_id']}\nevent: {event['event']}\n"
            f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        ).encode("utf-8")
    return [raw]


def test_config_precedence_and_ssot(tmp_path, monkeypatch):
    monkeypatch.setenv("PAR_URL", "http://par.example:9000/")
    monkeypatch.setenv("PA_URL", "http://pa.example:8000")
    monkeypatch.setenv("PAR_TOKEN", "tok-par")
    monkeypatch.setenv("PAR_MODEL", "model-env")
    assert resolve_base_url() == "http://par.example:9000"
    assert resolve_base_url("http://flag.example/") == "http://flag.example"
    assert resolve_token() == "tok-par"
    assert resolve_token("cli-token") == "cli-token"
    assert resolve_model() == "model-env"
    assert resolve_model("flag-model") == "flag-model"

    monkeypatch.delenv("PAR_URL")
    monkeypatch.delenv("PA_URL")
    node_dir = tmp_path / "bootstrap" / "nodes"
    node_dir.mkdir(parents=True)
    (node_dir / "dice-lab.node.env").write_text(
        "NODE_DICE_LAB_IP=100.10.20.30\n", encoding="utf-8"
    )
    monkeypatch.setenv("SSOT", str(tmp_path))
    assert resolve_base_url() == "http://100.10.20.30:8000"


def test_sse_parser_handles_utf8_chunks_comments_and_multiline(monkeypatch):
    raw = (
        "retry: 2000\n: connected\n\n"
        'id: 7\nevent: token\ndata: {"event_id":7,"event":"token","data":{"text":"สวัสดี"}}\n\n'
        "id: 8\nevent: turn_complete\ndata: {\n"
        'data: "event_id":8,"event":"turn_complete","data":{"answer":"ok"}}\n\n'
    ).encode("utf-8")
    # Split in tiny chunks so multi-byte Thai characters cross chunk boundaries.
    chunks = [raw[i : i + 5] for i in range(0, len(raw), 5)]
    client = ParClient("http://fake")
    monkeypatch.setattr(
        client, "open_event_stream", lambda *a, **k: FakeResponse(chunks)
    )
    frames = list(client.iter_sse("sess-1", after=6))
    assert [f.event_id for f in frames] == [7, 8]
    assert frames[0].event == "token"
    assert frames[0].data["data"]["text"] == "สวัสดี"
    assert frames[1].event == "turn_complete"
    assert frames[1].data["data"]["answer"] == "ok"


def test_client_builds_last_event_id_header_and_maps_409(monkeypatch):
    captured: Dict[str, Any] = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        raise urllib.error.HTTPError(
            req.full_url,
            409,
            "Conflict",
            {},
            io.BytesIO(
                json.dumps(
                    {
                        "detail": {
                            "code": "session_busy",
                            "message": "busy",
                            "active_turn": {"run_id": "run_1", "source": "web"},
                        }
                    }
                ).encode("utf-8")
            ),
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = ParClient("http://fake", token="secret")
    with pytest.raises(ParAPIError) as excinfo:
        client.post_message("s1", {"prompt": "hi"})
    error = excinfo.value
    assert error.status == 409
    assert error.is_busy
    assert error.active_turn["run_id"] == "run_1"

    with pytest.raises(ParAPIError):
        client.open_event_stream("s1", after=12)
    assert "after=12" in captured["url"]
    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert headers["last-event-id"] == "12"
    assert headers["authorization"] == "Bearer secret"


def test_watch_session_reconnects_with_last_event_id(monkeypatch):
    events: List[Dict[str, Any]] = [
        {"event_id": 1, "event": "user_message", "session_id": "s", "data": {}},
        {"event_id": 2, "event": "token", "session_id": "s", "data": {"text": "a"}},
    ]
    calls: List[Optional[int]] = []
    client = ParClient("http://fake")

    def fake_iter(session_id, after=None, stop_event=None, read_timeout=25.0):
        calls.append(after)
        if len(calls) == 1:
            yield SSEFrame(event="user_message", data=events[0], event_id=1)
            return
        yield SSEFrame(event="token", data=events[1], event_id=2)
        if stop_event is not None:
            stop_event.set()

    monkeypatch.setattr(client, "iter_sse", fake_iter)
    import threading

    stop = threading.Event()
    seen: List[int] = []

    def on_event(event):
        seen.append(event["event_id"])

    client.watch_session("s", None, on_event, stop_event=stop, max_backoff=0.01)
    assert calls[0] is None
    assert calls[1] == 1
    assert seen == [1, 2]


def test_renderer_streams_tokens_tools_and_approvals():
    out = io.StringIO()
    renderer = Renderer(stream=out, color=False)
    envelopes = [
        {"event_id": 1, "event": "user_message", "session_id": "s", "data": {"content": "สวัสดี", "source": "shared", "client_id": "par-x"}},
        {"event_id": 2, "event": "turn_started", "session_id": "s", "turn_id": "t1", "data": {"run_id": "run_abc", "source": "shared", "model": "m1"}},
        {"event_id": 3, "event": "token", "session_id": "s", "turn_id": "t1", "data": {"text": "Hel"}},
        {"event_id": 4, "event": "token", "session_id": "s", "turn_id": "t1", "data": {"text": "lo"}},
        {"event_id": 5, "event": "tool_start", "session_id": "s", "turn_id": "t1", "data": {"name": "read_file", "arguments": {"path": "a.txt"}}},
        {"event_id": 6, "event": "tool_end", "session_id": "s", "turn_id": "t1", "data": {"name": "read_file", "output": "ok", "is_error": False}},
        {"event_id": 7, "event": "approval_required", "session_id": "s", "turn_id": "t1", "data": {"run_id": "run_abc", "pending_tool_calls": [{"name": "write_file"}]}},
        {"event_id": 8, "event": "turn_complete", "session_id": "s", "turn_id": "t1", "data": {"run_id": "run_abc", "answer": "Hello", "stop_reason": "complete", "total_steps": 1, "usage": {"total_tokens": 12}, "model": "m1"}},
    ]
    for env in envelopes:
        renderer.render_event(env, own_client_id="par-x")
    text = out.getvalue()
    assert "  you   สวัสดี" in text
    assert "  agent Hello" in text
    assert "  [ok] read_file" in text
    assert "approval needed · run_abc · write_file" in text
    assert "/approve run_abc" in text
    assert "[done] abc" in text and "1 step" in text and "12 tok" in text

    json_out = io.StringIO()
    json_renderer = Renderer(stream=json_out, json_mode=True)
    json_renderer.render_event(envelopes[2])
    parsed = json.loads(json_out.getvalue().strip())
    assert parsed["event"] == "token" and parsed["data"]["text"] == "Hel"


def test_renderer_tool_error_and_cancel():
    out = io.StringIO()
    renderer = Renderer(stream=out, color=False)
    renderer.render_event(
        {
            "event_id": 1,
            "event": "tool_end",
            "session_id": "s",
            "data": {"name": "shell", "output": "denied", "is_error": True},
        }
    )
    renderer.render_event(
        {
            "event_id": 2,
            "event": "turn_error",
            "session_id": "s",
            "data": {"run_id": "run_x", "detail": "boom"},
        }
    )
    text = out.getvalue()
    assert "[x] shell error: denied" in text
    assert "[error] x · boom" in text


class FakeParClient:
    base_url = "http://fake"

    def __init__(self) -> None:
        self.sessions: Dict[str, Dict[str, Any]] = {
            "first": self._snapshot("first", exists=True),
        }
        self.posts: List[Dict[str, Any]] = []
        self.cancelled: List[str] = []
        self.model_updates: List[Dict[str, Any]] = []
        self.approval_calls: List[Dict[str, Any]] = []
        self.sse_chunks: List[Dict[str, Any]] = []
        self.busy_sessions: set = set()
        self._on_event = None
        self._pending_events: List[Dict[str, Any]] = []

    def _snapshot(self, sid: str, exists: bool = False) -> Dict[str, Any]:
        return {
            "session_id": sid,
            "exists": exists or sid in self.sessions,
            "messages": [],
            "model": None,
            "active_turn": None,
            "last_event_id": 0,
            "pending_approvals": [],
        }

    def get_session(self, sid: str) -> Dict[str, Any]:
        return self.sessions.get(sid, self._snapshot(sid, exists=False))

    def create_session(self, session_id: Optional[str] = None, model=None) -> Dict[str, Any]:
        sid = session_id or "par-generated"
        if sid not in self.sessions:
            self.sessions[sid] = self._snapshot(sid, exists=True)
        return self.sessions[sid]

    def update_session(self, sid: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.model_updates.append({"session_id": sid, **payload})
        self.sessions.setdefault(sid, self._snapshot(sid, exists=True))["model"] = payload.get("model")
        return self.sessions[sid]

    def list_sessions(self) -> Dict[str, Any]:
        return {
            "sessions": [
                {
                    "session_id": sid,
                    "origin": "par",
                    "message_count": 0,
                    "preview": "",
                    "active": sid in self.busy_sessions,
                }
                for sid in self.sessions
            ]
        }

    def status(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "app": "TestApp",
            "env": "development",
            "model": "m",
            "active_turns": [],
            "pending_approvals": 0,
        }

    def post_message(self, sid: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if sid in self.busy_sessions:
            raise ParAPIError(
                "HTTP 409: busy",
                status=409,
                detail={"code": "session_busy", "active_turn": {"run_id": "run_remote", "source": "web"}},
            )
        self.posts.append({"session_id": sid, "payload": payload})
        turn_id = f"turn_{len(self.posts)}"
        run_id = f"run_{len(self.posts)}"
        self._emit(
            {"event_id": 900 + len(self.posts) * 2, "session_id": sid, "event": "turn_started", "turn_id": turn_id, "data": {"run_id": run_id, "source": "par", "client_id": payload.get("client_id")}}
        )
        self._emit(
            {"event_id": 901 + len(self.posts) * 2, "session_id": sid, "event": "turn_complete", "turn_id": turn_id, "data": {"run_id": run_id, "answer": "ok", "stop_reason": "complete"}}
        )
        return {"session_id": sid, "turn_id": turn_id, "run_id": run_id}

    def _emit(self, envelope: Dict[str, Any]) -> None:
        if self._on_event is None:
            self._pending_events.append(envelope)
            return
        self._on_event(envelope)

    def cancel(self, sid: str) -> Dict[str, Any]:
        self.cancelled.append(sid)
        return {"session_id": sid, "cancelled": True}

    def resolve_approval(self, sid, run_id, approved, reason=None, client_id=None):
        self.approval_calls.append(
            {"session_id": sid, "run_id": run_id, "approved": approved, "reason": reason}
        )
        self._emit(
            {"event_id": 950, "session_id": sid, "event": "turn_started", "turn_id": "turn_2", "data": {"run_id": "run_2", "source": "par", "client_id": client_id}}
        )
        self._emit(
            {"event_id": 951, "session_id": sid, "event": "turn_complete", "turn_id": "turn_2", "data": {"run_id": "run_2", "answer": "ok", "stop_reason": "complete"}}
        )
        return {"session_id": sid, "turn_id": "turn_2", "run_id": "run_2"}

    def watch_session(self, session_id, after, on_event, on_state=None, stop_event=None):
        self._on_event = on_event
        pending, self._pending_events = self._pending_events, []
        for envelope in list(self.sse_chunks) + pending:
            if envelope.get("session_id") == session_id:
                on_event(envelope)
        return None

    def iter_sse(self, session_id, after=None, stop_event=None, read_timeout=25.0):
        for envelope in self.sse_chunks:
            if envelope.get("session_id") == session_id:
                yield SSEFrame(
                    event=envelope["event"],
                    data=envelope,
                    event_id=envelope.get("event_id"),
                )


def test_repl_commands_resume_new_model_cancel_and_submit(monkeypatch):
    fake = FakeParClient()
    out = io.StringIO()
    renderer = Renderer(stream=out, color=False)
    repl = Repl(fake, renderer, session_id="first")
    inputs = iter(
        [
            "hello",  # submits turn
            "/cancel",
            "/model demo-model",
            "/new second",
            "/resume first",
            "/status",
            "/help",
            "/exit",
        ]
    )

    def fake_input(prompt=""):
        out.write(prompt)
        try:
            return next(inputs)
        except StopIteration:
            raise EOFError

    monkeypatch.setattr("builtins.input", fake_input)
    assert repl.run() == 0
    assert len(fake.posts) == 1
    post = fake.posts[0]
    assert post["session_id"] == "first"
    assert post["payload"]["prompt"] == "hello"
    assert post["payload"]["client_id"] == repl.client_id
    assert post["payload"]["message_id"].startswith("msg_")
    assert fake.cancelled == ["first"]
    assert fake.model_updates == [{"session_id": "first", "model": "demo-model"}]
    assert "second" in fake.sessions
    assert repl.session_id == "first"
    text = out.getvalue()
    assert "resume later with: par --resume first".lower() in text.lower()
    assert "/sessions" in text
    assert "session: first" in text
    assert "par-generated" not in text


def test_repl_rejects_second_submit_while_busy(monkeypatch):
    fake = FakeParClient()
    out = io.StringIO()
    repl = Repl(fake, Renderer(stream=out, color=False), session_id="first")
    repl.session_id = "first"
    repl.busy = True
    repl._submit("second")
    assert fake.posts == []
    assert "active turn" in out.getvalue()

    repl.busy = False
    fake.busy_sessions.add("first")
    repl._submit("third")
    assert fake.posts == []
    assert "Session is busy" in out.getvalue()
    assert repl.busy is True


def test_repl_wait_turn_survives_ctrl_c():
    fake = FakeParClient()
    out = io.StringIO()
    repl = Repl(fake, Renderer(stream=out, color=False), session_id="first")
    repl.session_id = "first"
    repl.busy = True
    calls = {"n": 0}

    class FlakyEvent:
        def wait(self, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt
            return True

    repl._turn_done = FlakyEvent()
    repl._wait_turn()  # must not raise NameError on the cancel timestamp
    assert calls["n"] == 2
    assert fake.cancelled == ["first"]


def test_repl_renders_events_dedupes_and_tracks_approvals():
    fake = FakeParClient()
    out = io.StringIO()
    renderer = Renderer(stream=out, color=False)
    repl = Repl(fake, renderer, session_id="first")
    repl.session_id = "first"
    gen = repl._generation
    events = [
        {"event_id": 1, "session_id": "first", "event": "user_message", "data": {"content": "hi", "client_id": "other", "source": "web"}},
        {"event_id": 2, "session_id": "first", "event": "turn_started", "turn_id": "t1", "data": {"run_id": "run_1", "source": "web"}},
        {"event_id": 3, "session_id": "first", "event": "token", "turn_id": "t1", "data": {"text": "ส"}},
        {"event_id": 3, "session_id": "first", "event": "token", "turn_id": "t1", "data": {"text": "ซ้ำ"}},
        {"event_id": 4, "session_id": "first", "event": "approval_required", "turn_id": "t1", "data": {"run_id": "run_1", "pending_tool_calls": [{"name": "write_file"}]}},
        {"event_id": 5, "session_id": "first", "event": "turn_complete", "turn_id": "t1", "data": {"run_id": "run_1", "answer": "", "stop_reason": "awaiting_approval", "approval": {"run_id": "run_1", "pending_tool_calls": []}}},
    ]
    for event in events:
        repl._handle_event(gen, event)
    text = out.getvalue()
    assert "  web   hi" in text
    assert "ส" in text and "ซ้ำ" not in text
    assert "approval needed · run_1 · write_file" in text
    assert "/approve run_1" in text
    assert repl.last_event_id == 5
    assert repl.busy is False
    assert [item["run_id"] for item in repl.pending_approvals] == ["run_1"]

    # Another client's turn started while idle marks the session busy.
    repl._handle_event(
        gen,
        {"event_id": 6, "session_id": "first", "event": "turn_started", "turn_id": "t2", "data": {"run_id": "run_2", "source": "web"}},
    )
    assert repl.busy is True
    repl._handle_event(
        gen,
        {"event_id": 7, "session_id": "first", "event": "turn_error", "turn_id": "t2", "data": {"run_id": "run_2", "detail": "fail"}},
    )
    assert repl.busy is False
    assert "[error] 2 · fail" in out.getvalue()

    # Stale generation events from an old session attachment are ignored.
    repl._handle_event(gen - 1, {"event_id": 99, "session_id": "first", "event": "token", "data": {"text": "OLD"}})
    assert "OLD" not in out.getvalue()


def test_cli_send_streams_and_exits_with_turn_status(capsys):
    fake = FakeParClient()
    fake.sessions["s1"] = fake._snapshot("s1", exists=True)
    fake.sse_chunks = [
        {"event_id": 1, "session_id": "s1", "event": "user_message", "turn_id": "turn_1", "data": {"content": "hello", "client_id": "someone", "source": "shared"}},
        {"event_id": 2, "session_id": "s1", "event": "turn_started", "turn_id": "turn_1", "data": {"run_id": "run_1", "source": "shared"}},
        {"event_id": 3, "session_id": "s1", "event": "token", "turn_id": "turn_1", "data": {"text": "Hi"}},
        {"event_id": 4, "session_id": "s1", "event": "turn_complete", "turn_id": "turn_1", "data": {"run_id": "run_1", "answer": "Hi", "stop_reason": "complete", "total_steps": 1, "usage": {"total_tokens": 3}}},
    ]
    args = build_parser().parse_intermixed_args(["send", "--session", "s1", "hello", "world"])
    assert _cmd_send(fake, args) == 0
    output = capsys.readouterr().out
    assert "  agent Hi" in output
    assert "[done] 1" in output
    assert fake.posts[0]["payload"]["prompt"] == "hello world"

    # JSON mode emits one valid JSON envelope per line.
    fake.posts.clear()
    fake.sse_chunks = [dict(item) for item in fake.sse_chunks]
    args_json = build_parser().parse_intermixed_args(["send", "--json", "--session", "s1", "hello"])
    assert _cmd_send(fake, args_json) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert [json.loads(line)["event"] for line in lines][-1] == "turn_complete"


def test_cli_send_busy_and_error_exit_codes(capsys):
    fake = FakeParClient()
    fake.sessions["s1"] = fake._snapshot("s1", exists=True)
    fake.busy_sessions.add("s1")
    args = build_parser().parse_intermixed_args(["send", "--session", "s1", "hi"])
    assert _cmd_send(fake, args) == 1
    assert "session is busy" in capsys.readouterr().err

    fake.busy_sessions.discard("s1")
    fake.sse_chunks = [
        {"event_id": 1, "session_id": "s1", "event": "turn_started", "turn_id": "turn_1", "data": {"run_id": "run_1", "source": "shared"}},
        {"event_id": 2, "session_id": "s1", "event": "turn_error", "turn_id": "turn_1", "data": {"run_id": "run_1", "detail": "boom"}},
    ]
    assert _cmd_send(fake, args) == 1
    assert "boom" in capsys.readouterr().out


def test_cli_help_and_version_example_text():
    parser = build_parser()
    help_text = parser.format_help()
    for flag in ("--resume", "--session", "--json", "--max-steps", "--style"):
        assert flag in help_text
    assert "Examples:" in help_text


class FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_renderer_style_resolution_and_ascii_fallback(monkeypatch):
    from par.renderer import resolve_style

    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("PAR_STYLE", raising=False)

    assert resolve_style("status") == "status"
    assert resolve_style("bogus") == "auto"
    plain = io.StringIO()
    renderer = Renderer(stream=plain, color=False, style="status")
    assert renderer.style == "inline" and renderer.tty is False

    tty = FakeTTY()
    status = Renderer(stream=tty, color=False, style="auto")
    assert status.style == "status" and status._bar_enabled is True

    inline = Renderer(stream=FakeTTY(), color=False, style="inline")
    assert inline.style == "inline" and inline._bar_enabled is False


def test_status_bar_tracks_working_remote_approval_and_ready(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    out = FakeTTY()
    renderer = Renderer(stream=out, color=False, style="status", max_steps=8)
    renderer.set_session("par-41ee79a8", "deepseek.v3.2")
    renderer.render_event(
        {"event_id": 0, "event": "user_message", "turn_id": "t1", "data": {"content": "x", "client_id": "c1", "source": "par"}},
        own_client_id="c1",
    )
    renderer.turn_local_start()
    renderer.render_event(
        {"event_id": 1, "event": "turn_started", "turn_id": "t1", "data": {"run_id": "run_1", "model": "deepseek.v3.2"}},
        own_client_id="c1",
    )
    renderer.render_event({"event_id": 2, "event": "token", "turn_id": "t1", "data": {"text": "hi"}})
    renderer.render_event({"event_id": 3, "event": "tool_start", "turn_id": "t1", "data": {"name": "calculator", "arguments": {"expression": "2+2"}}})
    text = out.getvalue()
    assert "working" in text and "step 2/8" in text and "deepseek.v3.2" in text
    assert "calculator" in text

    renderer.render_event({"event_id": 4, "event": "tool_end", "turn_id": "t1", "data": {"name": "calculator", "output": "4", "is_error": False}})
    renderer.render_event({"event_id": 5, "event": "approval_required", "turn_id": "t1", "data": {"run_id": "run_5", "pending_tool_calls": [{"name": "run_command", "arguments": {"command": "ls -la"}}]}})
    text = out.getvalue()
    assert "approval needed: run_command" in text
    assert "$ run_command" in text

    renderer.render_event({"event_id": 6, "event": "turn_complete", "turn_id": "t1", "data": {"run_id": "run_5", "answer": "done", "stop_reason": "awaiting_approval"}})
    text = out.getvalue()
    assert "paused" in text and "awaiting approval" in text
    assert "ready" in text and "par-41ee79a8" in text
    assert renderer._bar_state == "ready"


def test_status_bar_marks_remote_turn_and_prompt_roundtrip(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    out = FakeTTY()
    renderer = Renderer(stream=out, color=False, style="status")
    renderer.set_session("s1", "m1")
    renderer.render_event(
        {"event_id": 1, "event": "turn_started", "turn_id": "t2", "data": {"run_id": "run_2", "source": "web"}},
        own_client_id="c1",
    )
    assert renderer._bar_state == "remote"
    assert "web is streaming" in out.getvalue()

    renderer.render_event({"event_id": 2, "event": "turn_complete", "turn_id": "t2", "data": {"run_id": "run_2", "answer": "ok", "stop_reason": "complete"}})
    renderer.prepare_prompt()
    out.write("par[s1] > ")
    renderer.prompt_done()
    assert renderer._prompt_live is False

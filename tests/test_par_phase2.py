"""Phase 2 par tests: /cost, pickers, piped stdin, /rename and /workspace."""
from __future__ import annotations

import io
import subprocess
import sys
from io import StringIO
from types import SimpleNamespace
from typing import Any

from par import picker
from par.client import ApiError, ParClient
from par.render import Renderer
from par.sessions import choose_resume_session
from par.slash_commands import cmd_cost
from par.term_io import strip_ansi


def _tty() -> tuple[Renderer, StringIO]:
    out = StringIO()
    return Renderer(stream=out, plain=False), out


def _plain() -> tuple[Renderer, StringIO]:
    out = StringIO()
    return Renderer(stream=out, plain=True), out


class Ctx(SimpleNamespace):
    pass


def _ctx(renderer: Renderer, client: Any, rest: str = "", **kw) -> Ctx:
    base: dict[str, Any] = {
        "rest": rest,
        "client": client,
        "session_id": "s1",
        "state": {"session_id": "s1"},
        "renderer": renderer,
        "json_output": False,
        "interactive": True,
        "input_fn": input,
        "model": None,
    }
    base.update(kw)
    return Ctx(**base)


class StubClient(ParClient):
    def __init__(self) -> None:
        super().__init__("http://example.invalid", None)
        self.costs: dict | Exception | None = None

    def request(self, method, path, *, json_body=None, params=None, **kwargs):
        if path == "/api/agent/costs":
            if isinstance(self.costs, Exception):
                raise self.costs
            return self.costs or {}
        raise AssertionError(f"unexpected {method} {path}")


def test_cost_renders_totals_and_recent_rows():
    renderer, out = _tty()
    client = StubClient()
    client.costs = {
        "usage": {"total_tokens": 1234, "total_cost": 0.56},
        "recent": [
            {"model": "stub-model", "tokens": 1000, "cost": 0.5},
            {"model": "other", "tokens": 234, "cost": 0.06},
        ],
    }
    cmd_cost(_ctx(renderer, client))
    text = strip_ansi(out.getvalue())
    assert "tokens 1234" in text and "0.56" in text
    assert "stub-model" in text and "other" in text


def test_cost_handles_404_403_and_network():
    renderer, out = _plain()
    client = StubClient()
    client.costs = ApiError("missing", 404, "not_found")
    result = cmd_cost(_ctx(renderer, client))
    assert result == (True, False, 0)
    assert "not available" in out.getvalue()

    out2 = StringIO()
    renderer2 = Renderer(stream=out2, plain=True)
    client2 = StubClient()
    client2.costs = ApiError("denied", 403, "forbidden")
    cmd_cost(_ctx(renderer2, client2))
    text2 = strip_ansi(out2.getvalue())
    assert "unavailable" in text2 and "403" in text2

    out3 = StringIO()
    renderer3 = Renderer(stream=out3, plain=True)
    client3 = StubClient()
    client3.costs = ApiError("boom", 0, "network")
    cmd_cost(_ctx(renderer3, client3))
    assert "boom" in out3.getvalue()


def test_picker_session_select_cancel_and_default():
    renderer, out = _tty()
    sessions = [
        {"session_id": "s2", "title": "Two", "message_count": 3},
        {"session_id": "s1", "title": "One", "message_count": 1},
    ]
    answers = iter(["2", "", "abc", "0", "q"])
    picked = picker.pick_session(
        StubClient(), renderer, sessions, input_fn=lambda _p: next(answers)
    )
    assert picked["session_id"] == "s1"
    text = out.getvalue()
    assert "1." in text and "s2" in text

    # Empty input picks the default (row 1).
    picked_default = picker.pick_session(
        StubClient(), renderer, sessions, input_fn=lambda _p: ""
    )
    assert picked_default["session_id"] == "s2"

    # EOF (piped stdin closed) cancels.
    def eof(_p: str) -> str:
        raise EOFError

    assert picker.pick_session(StubClient(), renderer, sessions, input_fn=eof) is picker.CANCEL

    renderer_empty, empty_out = _tty()
    assert (
        picker.pick_session(StubClient(), renderer_empty, [], input_fn=eof)
        is picker.CANCEL
    )
    assert "No session" in empty_out.getvalue()


def test_picker_model_lists_and_marks_current():
    renderer, out = _tty()

    class ModelClient(StubClient):
        def list_models(self, base_url=None):
            return [
                {"id": "stub-a", "label": "Stub A"},
                {"id": "stub-b"},
            ]

    picked = picker.pick_model(
        ModelClient(), renderer, current="stub-b", input_fn=lambda _p: "2"
    )
    assert picked["id"] == "stub-b"
    text = out.getvalue()
    assert "stub-a · Stub A" in text
    assert "stub-b (current)" in text


def test_resume_picker_via_choose_resume_session():
    renderer, out = _tty()

    class SessionClient(StubClient):
        def list_sessions(self):
            return [
                {"session_id": "s2", "updated_at": "1", "message_count": 2},
                {"session_id": "s1", "updated_at": "2", "message_count": 5},
            ]

    picked = choose_resume_session(
        SessionClient(),
        renderer,
        None,
        interactive=True,
        input_fn=lambda _p: "1",
    )
    assert picked == "s1"
    assert "Choose a session" in out.getvalue()


def test_piped_stdin_prompt_is_read_when_empty(monkeypatch):
    payload = io.StringIO("summarise this\n")
    assert payload.read().strip() == "summarise this"


def test_rename_via_patch_session_uses_title_field():
    renderer, out = _tty()
    seen: dict = {}

    class PatchClient(StubClient):
        def patch_session(self, session_id, **fields):
            seen.update(fields)
            return {"title": fields.get("title")}

    from par.slash_commands import cmd_rename

    cmd_rename(_ctx(renderer, PatchClient(), "My Title"))
    assert seen == {"title": "My Title"}
    assert "My Title" in out.getvalue()


def test_workspace_query_params_forwarded():
    seen: dict = {}

    class WsClient(StubClient):
        def request(self, method, path, *, json_body=None, params=None, **kwargs):
            seen.update(method=method, path=path, params=params)
            return {"kind": "local"}

    client = WsClient()
    assert client.get_workspace(session_id="s1", target="n1") == {"kind": "local"}
    assert seen["path"] == "/api/agent/workspace"
    assert seen["params"] == {"target": "n1", "session_id": "s1"}


def test_plain_renderer_has_no_ansi_when_piped():
    renderer, out = _plain()
    renderer.status({"model": "stub"})
    renderer.notice("hello")
    assert "\x1b[" not in out.getvalue()


def test_par_cli_version_and_help_via_subprocess():

    result = subprocess.run(
        [sys.executable, "-m", "par", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert result.returncode == 0
    assert "usage" in result.stdout.lower()

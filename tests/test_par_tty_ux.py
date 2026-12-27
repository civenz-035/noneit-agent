"""Tests for par TTY UX: UTF-8 width, Thai clusters, spinner, markdown, commands."""
from __future__ import annotations

import io
import time
from io import StringIO
from types import SimpleNamespace

from par.client import ParClient
from par.render import Renderer
from par.slash_commands import cmd_cls, cmd_rename, cmd_workspace, workspace_summary
from par.spinner import Spinner
from par.term_io import (
    ClusterBuffer,
    char_width,
    configure_utf8_streams,
    display_width,
    is_combining,
    pad_display,
    strip_ansi,
    truncate_display,
)

THAI_SAMPLES = [
    "ฉันเป็นผู้ช่วยส่วนตัวของคุณครับ",
    "พิเศษ",
    "ได้เลย",
]


def _tty_renderer() -> tuple[Renderer, StringIO]:
    out = StringIO()
    return Renderer(stream=out, plain=False), out


def test_thai_clusters_keep_combining_marks_attached_char_by_char():
    for sample in THAI_SAMPLES:
        for chunk_size in (1, 2, 3, 5):
            buf = ClusterBuffer()
            emitted: list[str] = []
            for index in range(0, len(sample), chunk_size):
                piece = buf.feed(sample[index : index + chunk_size])
                if piece:
                    emitted.append(piece)
            tail = buf.flush()
            if tail:
                emitted.append(tail)
            assert "".join(emitted) == sample
            assert all(not is_combining(part[0]) for part in emitted)
            assert all(not is_combining(sample[i]) for i in _cluster_starts(sample))


def _cluster_starts(text: str) -> list[int]:
    return [i for i, ch in enumerate(text) if not is_combining(ch)]


def test_display_width_handles_thai_devanagari_and_cjk():
    assert display_width("abc") == 3
    assert display_width("ฉัน") == 2
    assert display_width("พิเศษ") == 4
    assert display_width("ได้เลย") == 5
    assert display_width("नमस्ते") == 4
    assert display_width("你好") == 4
    assert display_width("*") == 1
    assert char_width("\u0e31") == 0
    assert strip_ansi("\x1b[31mred\x1b[0m") == "red"
    assert display_width("\x1b[31mred\x1b[0m") == 3
    assert pad_display("ฉัน", 5) == "ฉัน   "
    truncated = truncate_display("ฉันเป็นผู้ช่วย", 6)
    assert display_width(truncated) <= 6
    assert truncated.endswith("…")


def test_configure_utf8_streams_skips_capture_streams():
    buffer = StringIO()
    configure_utf8_streams(buffer, None)

    class Capture:
        def __init__(self) -> None:
            self.buffer = io.BytesIO()

        def write(self, text: str) -> int:
            return len(text)

    capture = Capture()
    configure_utf8_streams(capture)
    assert buffer.getvalue() == ""


def test_spinner_disabled_writes_nothing_and_enabled_clears_line():
    out = StringIO()
    disabled = Spinner(out, enabled=False)
    assert disabled.start("thinking…") is False
    disabled.stop()
    assert out.getvalue() == ""

    non_tty = StringIO()
    assert Spinner(non_tty, enabled=True, interval=0.01).start("x") is False
    assert non_tty.getvalue() == ""

    class TtyBuffer(StringIO):
        def isatty(self) -> bool:
            return True

    out2 = TtyBuffer()
    spin = Spinner(out2, enabled=True, interval=0.01)
    assert spin.start("thinking…") is True
    time.sleep(0.05)
    spin.stop()
    written = out2.getvalue()
    assert "thinking…" in written
    assert written.startswith("\r")
    assert written.endswith("\r")


def test_plain_json_and_non_tty_renderer_has_no_ansi_or_spinner():
    plain_out = StringIO()
    plain = Renderer(stream=plain_out, plain=True)
    assert plain._spinner.enabled is False
    assert plain.render_markdown("```py\nprint(1)\n```") == "    print(1)"
    plain.tool_start("echo", {"text": "hi"})
    plain.tool_end("echo", True, output="ok")
    plain.header(version="0.6.0", server="http://x", session_id="s1")
    plain.clear_screen()
    assert "\x1b[" not in plain_out.getvalue()

    non_tty_out = StringIO()
    non_tty = Renderer(stream=non_tty_out)
    assert non_tty.plain is True
    assert non_tty._spinner.enabled is False


def test_tty_markdown_renders_code_fences_bullets_and_headings():
    renderer, _ = _tty_renderer()
    rendered = renderer.render_markdown(
        "## Plan\n```python\nprint(1)\n```\n- first\n1. second"
    )
    plain_text = strip_ansi(rendered)
    assert "Plan" in plain_text
    assert "╭─ python" in plain_text
    assert "│ print(1)" in plain_text
    assert "╰─" in plain_text
    assert "```" not in plain_text
    assert "• first" in plain_text
    assert "1. second" in plain_text
    assert "\x1b[" in rendered


def test_tty_tool_badges_and_header():
    renderer, out = _tty_renderer()
    renderer.tool_start("echo", {"text": "hi"}, step=1)
    renderer.tool_end("echo", True, output="hello")
    renderer.header(
        version="0.6.0",
        server="http://127.0.0.1:8000",
        session_id="s1",
        title="Demo",
        model="stub",
        workspace="local · /tmp (default)",
    )
    text = strip_ansi(out.getvalue())
    assert '▸ echo ({"text": "hi"}) · step 1' in text
    assert "└ echo -> ok · hello" in text
    assert "NoneIT CLI v0.6.0" in text
    assert "http://127.0.0.1:8000" in text
    assert "s1 · Demo" in text
    assert "stub" in text
    assert "local · /tmp (default)" in text
    assert "/help commands · /sessions switch · @file attach · Ctrl+C cancel" in text


def test_tty_footer_includes_elapsed_and_plain_footer_does_not():
    renderer, out = _tty_renderer()
    renderer.footer("stub", 2, 15, elapsed=1.25)
    text = strip_ansi(out.getvalue())
    assert "stub · 2 steps · 15 tokens · 1.2s" in text

    renderer2, out2 = _tty_renderer()
    renderer2.footer("stub", 1, 0, elapsed=0.4)
    assert "0 steps" not in strip_ansi(out2.getvalue())
    assert "1 step · 400ms" in strip_ansi(out2.getvalue())

    plain_out = StringIO()
    Renderer(stream=plain_out, plain=True).footer("stub", 2, 15, elapsed=1.25)
    assert "1.2s" not in plain_out.getvalue()


def test_tty_token_stream_buffers_thai_clusters_until_flush():
    renderer, out = _tty_renderer()
    renderer.token("ฉ")
    renderer.token("ั")
    assert out.getvalue() == ""
    renderer.token("น")
    assert out.getvalue() == "ฉั"
    renderer.token("เป็น")
    assert out.getvalue() == "ฉันเป็"
    renderer.finish_answer()
    assert strip_ansi(out.getvalue()).strip() == "ฉันเป็น"
    assert out.getvalue().endswith("\n")


def test_help_groups_commands_and_includes_new_ones():
    renderer, out = _tty_renderer()
    renderer.help()
    text = strip_ansi(out.getvalue())
    for expected in ("[Session]", "[Runtime]", "[Approvals]", "[Screen]"):
        assert expected in text
    for command in ("/rename", "/workspace", "/cls", "/help", "/exit"):
        assert command in text


class _FakeClient:
    def __init__(self, session: dict, workspace: dict) -> None:
        self.session = session
        self.workspace = workspace
        self.patched: dict = {}
        self.workspace_calls: list[dict] = []

    def get_session(self, session_id: str) -> dict:
        return self.session

    def patch_session(self, session_id: str, **fields) -> dict:
        self.patched = fields
        self.session = {**self.session, **fields}
        return self.session

    def get_workspace(self, session_id=None, target=None) -> dict:
        self.workspace_calls.append({"session_id": session_id, "target": target})
        return self.workspace


def _ctx(renderer: Renderer, client: _FakeClient, rest: str) -> SimpleNamespace:
    return SimpleNamespace(
        rest=rest,
        client=client,
        session_id="s1",
        state={"session_id": "s1"},
        renderer=renderer,
        json_output=False,
    )


def test_rename_shows_and_updates_session_title():
    renderer, out = _tty_renderer()
    client = _FakeClient({"title": "Old"}, {"kind": "local", "root": "/tmp"})
    cmd_rename(_ctx(renderer, client, ""))
    assert "Old" in strip_ansi(out.getvalue())
    cmd_rename(_ctx(renderer, client, "My Session"))
    assert client.patched == {"title": "My Session"}
    assert "My Session" in strip_ansi(out.getvalue())
    cmd_rename(_ctx(renderer, client, "x" * 121))
    assert client.patched == {"title": "My Session"}


def test_workspace_command_and_summary():
    renderer, out = _tty_renderer()
    payload = {
        "kind": "local",
        "root": "/tmp/work",
        "display_uri": "/tmp/work",
        "is_default": True,
        "source": "session",
    }
    client = _FakeClient({}, payload)
    cmd_workspace(_ctx(renderer, client, "other"))
    assert client.workspace_calls[-1] == {"session_id": "s1", "target": "other"}
    text = strip_ansi(out.getvalue())
    assert "local" in text and "/tmp/work" in text and "(default)" in text
    assert workspace_summary(client, "s1") == "local · /tmp/work · (default)"


def test_workspace_summary_falls_back_when_offline():
    class Broken:
        def get_workspace(self, **kwargs):
            raise RuntimeError("offline")

    assert workspace_summary(Broken(), "s1") == ""


def test_cls_clears_only_in_tty_mode():
    renderer, out = _tty_renderer()
    client = _FakeClient({}, {})
    cmd_cls(_ctx(renderer, client, ""))
    assert out.getvalue() == "\x1b[2J\x1b[H"

    plain_out = StringIO()
    plain = Renderer(stream=plain_out, plain=True)
    cmd_cls(_ctx(plain, client, ""))
    assert plain_out.getvalue() == ""


def test_client_get_workspace_passes_query_params():
    seen: dict = {}

    class StubClient(ParClient):
        def request(self, method, path, *, json_body=None, params=None, **kwargs):
            seen.update(method=method, path=path, params=params)
            return {"kind": "local"}

    client = StubClient("http://example.invalid", None)
    assert client.get_workspace(session_id="s1", target="n1") == {"kind": "local"}
    assert seen == {
        "method": "GET",
        "path": "/api/agent/workspace",
        "params": {"target": "n1", "session_id": "s1"},
    }

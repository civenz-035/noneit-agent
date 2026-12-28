"""Tests for the par Textual TUI, DSML sanitizer and line-count guard."""
from __future__ import annotations

import asyncio
import threading
from io import StringIO
from pathlib import Path

import pytest

from par.cli import build_parser
from par.render import Renderer
from par.stream_clean import StreamCleaner, clean_text
from par.tui.app import ParTuiApp
from par.tui.screens import PickerScreen
from par.tui.widgets import (
    ApprovalBanner,
    AssistantTurnBlock,
    CollapsedToolGroup,
    CommandOutputCard,
    ContextSidebar,
    StatusBar,
    UserTurnCard,
)

ROOT = Path(__file__).resolve().parents[1]


def test_all_par_python_tcss_and_test_files_under_600_lines():
    checked = []
    for pattern in ("par/**/*.py", "par/**/*.tcss", "tests/test_par_*.py"):
        for path in ROOT.glob(pattern):
            if "__pycache__" in path.parts:
                continue
            checked.append(path)
    assert checked
    for path in checked:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines < 600, f"{path.relative_to(ROOT)} has {lines} lines"


def test_stream_clean_preserves_plain_text_and_strips_dsml():
    assert clean_text("hello < world and 2 > 1") == "hello < world and 2 > 1"
    raw = (
        "Answer: done "
        "<｜DSML｜function_calls><｜DSML｜invoke name=\"ures\">payload"
        "<｜DSML｜/function_calls> end"
    )
    cleaned = clean_text(raw)
    assert "DSML" not in cleaned
    assert "payload" not in cleaned
    assert cleaned.startswith("Answer: done ")
    assert cleaned.endswith(" end")


def test_stream_clean_handles_tags_split_across_chunks():
    chunks = ["ok ", "<｜DSML", "｜tool_call id=\"1\">", "secret", "<｜DSML｜/tool_call>", " tail"]
    cleaner = StreamCleaner()
    out = "".join(cleaner.feed(chunk) for chunk in chunks) + cleaner.flush()
    assert out == "ok  tail"
    cleaner2 = StreamCleaner()
    partial = cleaner2.feed("text <｜DS") + cleaner2.flush()
    assert partial == "text <｜DS"


def test_renderer_strips_dsml_from_streamed_answer():
    out = StringIO()
    renderer = Renderer(stream=out, plain=True)
    renderer.token("Visible <｜DSML｜function_calls>")
    renderer.token("hidden<｜DSML｜/function_calls> tail")
    renderer.finish_answer()
    text = out.getvalue()
    assert "Visible" in text and "tail" in text
    assert "DSML" not in text and "hidden" not in text


class FakeClient:
    def __init__(self, events: list[dict], wait_on_approval: bool = False) -> None:
        self.events = events
        self.wait_on_approval = wait_on_approval
        self.resolved: list[tuple] = []
        self.cancelled = False
        self.submitted: list[tuple] = []
        self._approval_event = threading.Event()

    def get_session(self, sid: str) -> dict:
        return {"session_id": sid, "last_event_id": 0, "title": "Demo"}

    def list_sessions(self) -> list[dict]:
        return [
            {"session_id": "s1", "title": "Demo"},
            {"session_id": "s2", "title": "Other"},
        ]

    def get_workspace(self, session_id=None, target=None) -> dict:
        return {"kind": "local", "root": "/tmp/work"}

    def get_costs(self, limit: int = 10) -> dict:
        return {"usage": {"total_tokens": 42, "total_cost": 0.03}}

    def submit_message(self, sid: str, prompt: str, **kwargs) -> dict:
        self.submitted.append((sid, prompt))
        return {"turn_id": "t1"}

    def patch_session(self, sid: str, **fields) -> dict:
        return fields

    def create_session(self) -> dict:
        return {"session_id": "s3"}

    def list_models(self, base_url=None) -> list[dict]:
        return [{"id": "stub-a"}, {"id": "stub-b"}]

    def resolve_approval(self, sid, run_id, approved, reason=None) -> dict:
        self.resolved.append((sid, run_id, approved))
        self._approval_event.set()
        return {}

    def cancel_session(self, sid: str) -> dict:
        self.cancelled = True
        return {}

    def iter_events(self, sid, after=0, follow=True, stop_event=None):
        for event in self.events:
            if stop_event is not None and stop_event.is_set():
                yield {"event": "turn_cancelled", "data": {}}
                return
            yield event
            if (
                self.wait_on_approval
                and event.get("event") == "approval_required"
            ):
                self._approval_event.wait(timeout=2.0)
                yield {"event": "approval_resolved", "data": {}}
                continued = dict(event, event="turn_complete", data={"answer": "approved"})
                yield continued
                return


async def _wait(pilot, app: ParTuiApp) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.asyncio
async def test_tui_mounts_and_renders_streaming_turn():
    events = [
        {"event": "step_started", "data": {"step_number": 1}},
        {"event": "token", "data": {"text": "Hello "}},
        {"event": "tool_start", "data": {"name": "read_file", "arguments": {"path": "a.py"}}},
        {"event": "tool_end", "data": {"name": "read_file", "is_error": False, "output": "ok"}},
        {"event": "tool_start", "data": {"name": "shell", "arguments": {"command": "ls"}}},
        {"event": "tool_end", "data": {"name": "shell", "is_error": False, "output": "a.py"}},
        {"event": "token", "data": {"text": "<｜DSML｜function_calls><｜DSML｜/function_calls>"}},
        {"event": "token", "data": {"text": "world"}},
        {"event": "turn_complete", "data": {"answer": "Hello world"}},
    ]
    client = FakeClient(events)
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        composer = app.query_one("#composer")
        composer.focus()
        await pilot.press(*"hi")
        await pilot.press("enter")
        await _wait(pilot, app)
        assert client.submitted and client.submitted[0][1] == "hi"
        assert len(list(app.query(UserTurnCard))) == 1
        blocks = list(app.query(AssistantTurnBlock))
        assert len(blocks) == 1
        assert blocks[0].text_content == "Hello world"
        groups = list(app.query(CollapsedToolGroup))
        assert len(groups) == 1
        assert groups[0].counts() == {"reads": 1, "edits": 0, "commands": 0}
        assert not groups[0].expanded
        cards = list(app.query(CommandOutputCard))
        assert len(cards) == 1 and "a.py" in cards[0].full_output
        status = str(app.query_one(StatusBar).render())
        assert "shells 1" in status
        sidebar_text = " ".join(
            str(w.content)
            for w in app.query_one(ContextSidebar).query("Static")
        )
        assert "Connected" in sidebar_text
        assert "/tmp/work" in sidebar_text and "stub" in sidebar_text


@pytest.mark.asyncio
async def test_tui_tool_group_expands_on_click():
    events = [
        {"event": "tool_start", "data": {"name": "read_file", "arguments": {"path": "a.py"}}},
        {"event": "tool_end", "data": {"name": "read_file", "is_error": False, "output": "ok"}},
        {"event": "turn_complete", "data": {"answer": "done"}},
    ]
    app = ParTuiApp(FakeClient(events), "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.query_one("#composer").focus()
        await pilot.press(*"go")
        await pilot.press("enter")
        await _wait(pilot, app)
        group = app.query_one(CollapsedToolGroup)
        assert not group.expanded
        await pilot.click(group._header)
        await pilot.pause()
        assert group.expanded
        app.action_toggle_tools()
        await pilot.pause()
        assert not group.expanded


@pytest.mark.asyncio
async def test_tui_approval_banner_approve_and_reject():
    events = [
        {
            "event": "approval_required",
            "run_id": "r1",
            "data": {"pending_tool_calls": [{"name": "shell"}]},
        },
    ]
    client = FakeClient(events, wait_on_approval=True)
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.query_one("#composer").focus()
        await pilot.press(*"go")
        await pilot.press("enter")
        for _ in range(20):
            await pilot.pause()
            if app.query_one(ApprovalBanner).has_class("visible"):
                break
        banner = app.query_one(ApprovalBanner)
        assert banner.has_class("visible")
        await pilot.click("#approve-yes")
        await _wait(pilot, app)
        assert client.resolved == [("s1", "r1", True)]
        assert not banner.has_class("visible")


@pytest.mark.asyncio
async def test_tui_escape_interrupts_running_turn():
    entered = threading.Event()

    class SlowClient(FakeClient):
        def iter_events(self, sid, after=0, follow=True, stop_event=None):
            yield {"event": "token", "data": {"text": "partial"}}
            entered.set()
            for _ in range(3000):
                if stop_event is not None and stop_event.is_set():
                    yield {"event": "turn_cancelled", "data": {}}
                    return
                threading.Event().wait(0.01)
            yield {"event": "turn_complete", "data": {"answer": "late"}}

    client = SlowClient([])
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.query_one("#composer").focus()
        await pilot.press(*"go")
        await pilot.press("enter")
        await asyncio.to_thread(entered.wait, 2.0)
        await pilot.pause()
        await pilot.press("escape")
        await _wait(pilot, app)
        assert client.cancelled
        assert "[cancelled]" in app.query_one(AssistantTurnBlock).text_content


@pytest.mark.asyncio
async def test_tui_palette_and_actions():
    app = ParTuiApp(FakeClient([]), "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+p")
        await pilot.pause()
        assert app.screen.__class__.__name__ == "CommandPalette"
        await pilot.press("escape")
        await pilot.pause()
        sidebar = app.query_one(ContextSidebar)
        assert sidebar.display
        app.action_toggle_sidebar()
        await pilot.pause()
        assert not sidebar.display
        app.action_toggle_sidebar()
        app.query_one("#composer").focus()
        await pilot.press(*"hello")
        await pilot.press("enter")
        await app.run_action("clear_view")
        await pilot.pause()
        assert len(list(app.query(UserTurnCard))) == 0


@pytest.mark.asyncio
async def test_tui_session_and_model_and_workspace_pickers():
    client = FakeClient([])
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.action_switch_session()
        await pilot.pause()
        assert isinstance(app.screen, PickerScreen)
        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()
        assert app.session_id == "s2"

        app.action_switch_model()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, PickerScreen)
        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()
        assert app.model == "stub-b"

        app.action_switch_workspace()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, PickerScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, PickerScreen)


@pytest.mark.asyncio
async def test_tui_sidebar_hides_on_narrow_screen():
    app = ParTuiApp(FakeClient([]), "s1", model="stub")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.screen.has_class("narrow")
        assert not app.query_one(ContextSidebar).display
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert not app.screen.has_class("narrow")
        assert app.query_one(ContextSidebar).display


def test_cli_no_tui_flag_parses():
    parser = build_parser()
    args = parser.parse_args(["chat", "--no-tui"])
    assert args.no_tui is True
    legacy = parser.parse_args(["chat", "--legacy-repl"])
    assert legacy.no_tui is True
    plain = parser.parse_args(["chat", "--plain"])
    assert getattr(plain, "no_tui", False) is False

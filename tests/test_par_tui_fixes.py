"""Pilot tests for the par TUI UX fixes (approvals, output cards, autocomplete, DSML)."""
from __future__ import annotations

import asyncio

import pytest

from par.stream_clean import StreamCleaner, clean_text
from par.tui.app import ParTuiApp
from par.tui.widgets import (
    ApprovalBanner,
    ApprovalPill,
    AssistantTurnBlock,
    CommandOutputCard,
    StatusBar,
    shorten_path,
)
from tests.test_par_tui import FakeClient, _wait


async def _wait_for(pilot, predicate, tries: int = 150) -> bool:
    for _ in range(tries):
        await pilot.pause()
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


def _approval_events() -> list[dict]:
    return [
        {"event": "step_started", "data": {"step_number": 1}},
        {
            "event": "approval_required",
            "run_id": "r1",
            "data": {"pending_tool_calls": [{"name": "run_command", "arguments": {"command": "dir"}}]},
        },
    ]


@pytest.mark.asyncio
async def test_approval_banner_labels_visible_height_and_ctrl_y():
    client = FakeClient(_approval_events(), wait_on_approval=True)
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        composer = app.query_one("#composer")
        composer.focus()
        await pilot.press(*"hi")
        await pilot.press("enter")
        banner = app.query_one(ApprovalBanner)
        assert await _wait_for(pilot, lambda: banner.has_class("visible"))
        pills = list(app.query(ApprovalPill))
        labels = " ".join(str(p.render()) for p in pills)
        assert "Approve" in labels and "Always" in labels and "Reject" in labels
        for pill in pills:
            assert pill.region.height >= 1
            assert str(pill.render()).strip()
        label = app.query_one("#approval-label")
        assert "run_command" in str(label.render()) and "dir" in str(label.render())
        await pilot.press("ctrl+y")
        await _wait(pilot, app)
        assert client.resolved == [("s1", "r1", True)]
        assert not banner.has_class("visible")


@pytest.mark.asyncio
async def test_slash_approve_resolves_pending_approval():
    client = FakeClient(_approval_events(), wait_on_approval=True)
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        compose = app.query_one("#composer")
        compose.focus()
        compose.value = "hi"
        await pilot.press("enter")
        banner = app.query_one(ApprovalBanner)
        assert await _wait_for(pilot, lambda: banner.has_class("visible"))
        compose.value = "/approve"
        await pilot.press("enter")
        await _wait(pilot, app)
        assert client.resolved == [("s1", "r1", True)]


@pytest.mark.asyncio
async def test_run_command_renders_output_card_and_expands():
    output = "\n".join(f"line {i}" for i in range(1, 16))
    events = [
        {"event": "tool_start", "data": {"name": "run_command", "arguments": {"command": "seq 15"}}},
        {
            "event": "tool_end",
            "data": {
                "name": "run_command",
                "is_error": False,
                "output": {"stdout": output, "stderr": "", "exit_code": 0},
            },
        },
        {"event": "turn_complete", "data": {"answer": "done", "usage": {"total_tokens": 12}}},
    ]
    client = FakeClient(events)
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        compose = app.query_one("#composer")
        compose.focus()
        compose.value = "run seq"
        await pilot.press("enter")
        await _wait(pilot, app)
        cards = list(app.query(CommandOutputCard))
        assert len(cards) == 1
        card = cards[0]
        assert card.command == "seq 15"
        assert card.line_count == 15
        preview = str(card._body.render())
        assert "line 1" in preview and "line 15" not in preview
        card.toggle_all()
        assert "line 15" in str(card._body.render())
        status = str(app.query_one(StatusBar).render())
        assert "shells 1" in status and "tokens 42" in status


@pytest.mark.asyncio
async def test_dollar_shell_runs_locally_without_llm_call():
    client = FakeClient([])
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        compose = app.query_one("#composer")
        compose.focus()
        compose.value = "$ echo hello-local"
        await pilot.press("enter")
        await _wait(pilot, app)
        cards = list(app.query(CommandOutputCard))
        assert len(cards) == 1
        assert "hello-local" in cards[0].full_output
        assert cards[0].ok is True
        assert client.submitted == []


@pytest.mark.asyncio
async def test_slash_autocomplete_popup_tab_completes_and_help_is_markdown():
    client = FakeClient([])
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        compose = app.query_one("#composer")
        compose.focus()
        await pilot.press("slash", "h", "e")
        popup = app.query_one("#slash-autocomplete")
        assert await _wait_for(pilot, lambda: popup.is_open)
        await pilot.press("tab")
        assert compose.value == "/help"
        await pilot.press("enter")
        await _wait(pilot, app)
        blocks = list(app.query(AssistantTurnBlock))
        assert blocks and "Help" in blocks[0].text_content
        assert client.submitted == []


def test_spaced_dsml_and_unclosed_tail_are_stripped():
    cleaner = StreamCleaner()
    out = "".join(cleaner.feed(c) for c in ["Start ", "< | DS", "ML | function_calls", " junk"])
    out += cleaner.flush()
    assert out == "Start "

    spaced = "a < | DSML | invoke name=\"x\">bad</ | DSML | invoke> b"
    assert clean_text(spaced) == "a  b"

    unclosed = "hello\n< | DSML | function_calls\n{\"name\": \"run\"}"
    assert clean_text(unclosed) == "hello\n"


def test_shorten_path_truncates_long_windows_path():
    long_path = "C:\\Users\\User\\AppData\\Local\\very\\long\\workspace\\project\\folder\\sub"
    shortened = shorten_path(long_path, 34)
    assert len(shortened) <= 34
    assert "…" in shortened

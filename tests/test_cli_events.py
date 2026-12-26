"""Tests for par event rendering, markdown output, and approval prompts."""
from __future__ import annotations

from io import StringIO

from par.approvals import (
    DECISION_ALWAYS,
    DECISION_APPROVE,
    DECISION_PENDING,
    DECISION_REJECT,
    parse_decision,
    prompt_for_approval,
)
from par.events import TurnTracker, handle_event
from par.render import Renderer


def _renderer():
    out = StringIO()
    return out, Renderer(out, plain=True)


def test_streaming_turn_renders_tools_tokens_and_footer_without_duplicate_answer():
    out, renderer = _renderer()
    tracker = TurnTracker()
    envelopes = [
        {"event": "user_message", "event_id": 1, "turn_id": "t1", "data": {"content": "hi"}},
        {"event": "tool_start", "event_id": 2, "turn_id": "t1", "data": {
            "name": "file_read",
            "arguments": {"path": "a.txt", "api_token": "secret-value"},
            "step": 1,
        }},
        {"event": "tool_end", "event_id": 3, "turn_id": "t1", "data": {
            "name": "file_read",
            "is_error": False,
            "output": "line one\nline two",
        }},
        {"event": "token", "event_id": 4, "turn_id": "t1", "data": {"text": "hello "}},
        {"event": "token", "event_id": 5, "turn_id": "t1", "data": {"text": "world"}},
        {"event": "turn_complete", "event_id": 6, "turn_id": "t1", "data": {
            "answer": "hello world",
            "stop_reason": "complete",
            "model": "stub-model",
            "total_steps": 2,
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        }},
    ]
    for envelope in envelopes:
        tracker = handle_event(envelope, renderer, tracker, verbose=False)
    text = out.getvalue()
    assert "You: hi" in text
    assert "→ file_read" in text
    assert '"api_token": "***"' in text
    assert "secret-value" not in text
    assert "← file_read ok · line one line two" in text
    assert text.count("hello world") == 1
    assert "— stub-model · 2 steps · 30 tokens" in text
    assert tracker.terminal is True
    assert tracker.outcome == "complete"
    assert tracker.exit_code == 0
    assert tracker.event_id == 6


def test_unstreamed_markdown_answer_and_command_footer_suppressed():
    out, renderer = _renderer()
    tracker = TurnTracker()
    handle_event(
        {
            "event": "turn_complete",
            "data": {
                "answer": "# Heading\n\n**bold** and `code`\n\n```py\nprint(1)\n```",
                "stop_reason": "command",
                "model": "command",
            },
        },
        renderer,
        tracker,
    )
    text = out.getvalue()
    assert "Heading" in text
    assert "bold" in text
    assert "**" not in text
    assert "code" in text
    assert "print(1)" in text
    assert "command" not in text


def test_tool_error_ignores_output_and_verbose_shows_full_output():
    out, renderer = _renderer()
    handle_event(
        {"event": "tool_end", "data": {"name": "shell", "is_error": True, "error": "boom"}},
        renderer,
        TurnTracker(),
    )
    assert "← shell error · boom" in out.getvalue()

    out2 = StringIO()
    renderer2 = Renderer(out2, plain=True)
    handle_event(
        {"event": "tool_end", "data": {"name": "shell", "is_error": False, "output": "a\nb"}},
        renderer2,
        TurnTracker(),
        verbose=True,
    )
    text2 = out2.getvalue()
    assert "← shell ok" in text2
    assert "  a" in text2 and "  b" in text2


def test_approval_events_and_terminal_errors():
    out, renderer = _renderer()
    tracker = TurnTracker()
    approval = {
        "event": "approval_required",
        "data": {
            "run_id": "run_1",
            "current_step": 1,
            "max_steps": 5,
            "pending_tool_calls": [{"name": "write_file", "arguments": {"path": "x"}}],
        },
    }
    tracker = handle_event(approval, renderer, tracker)
    assert tracker.awaiting_approval is True
    assert tracker.approval["run_id"] == "run_1"
    tracker = handle_event(
        {
            "event": "turn_complete",
            "data": {
                "answer": "",
                "stop_reason": "awaiting_approval",
                "awaiting_approval": True,
                "approval": {"run_id": "run_1"},
            },
        },
        renderer,
        tracker,
    )
    assert tracker.outcome == "awaiting_approval"
    assert "Approval required · run run_1" in out.getvalue()
    assert "• write_file" in out.getvalue()

    out_approved, renderer_approved = _renderer()
    handle_event(
        {
            "event": "approval_resolved",
            "data": {"approval_run_id": "run_1", "approved": False, "reason": "no"},
        },
        renderer_approved,
        TurnTracker(),
    )
    assert "Approval rejected · run run_1 · no" in out_approved.getvalue()

    for event, expected_code, outcome in (
        ({"event": "turn_cancelled", "data": {"reason": "stop"}}, 130, "cancelled"),
        ({"event": "turn_error", "data": {"detail": "bad"}}, 1, "error"),
        (
            {"event": "session_busy", "data": {"detail": {"message": "busy", "active_turn": {"turn_id": "t"}}}},
            1,
            "error",
        ),
    ):
        err_out, err_renderer = _renderer()
        done = handle_event(event, err_renderer, TurnTracker())
        assert done.exit_code == expected_code
        assert done.outcome == outcome
        assert err_out.getvalue().strip()


def test_approval_prompts_non_tty_and_interactive_choices():
    assert parse_decision("y") == DECISION_APPROVE
    assert parse_decision("reject") == DECISION_REJECT
    assert parse_decision("a") == DECISION_ALWAYS
    assert parse_decision("maybe") is None

    payload = {"run_id": "run_1", "pending_tool_calls": [{"name": "shell"}]}
    assert prompt_for_approval(payload, interactive=False) == DECISION_PENDING
    assert prompt_for_approval(payload, auto_approve=True, interactive=False) == DECISION_ALWAYS

    answers = iter(["maybe", "n"])
    out = StringIO()
    assert (
        prompt_for_approval(
            payload,
            interactive=True,
            input_fn=lambda _prompt: next(answers),
            output=out,
        )
        == DECISION_REJECT
    )
    assert "Please answer y, n, a or q." in out.getvalue()


def test_legacy_agent_stream_event_aliases():
    out, renderer = _renderer()
    tracker = TurnTracker()
    events = [
        {"event": "run_started", "data": {"run_id": "r1", "model": "legacy-model"}},
        {"event": "step_started", "step_number": 2, "data": {}},
        {"event": "tool_call", "data": {"name": "calc", "arguments": {"x": 1}}},
        {"event": "tool_result", "data": {"name": "calc", "output": "2", "is_error": False}},
        {"event": "token", "data": {"text": "legacy "}},
        {"event": "final_answer", "step_number": 2, "model": "legacy-model", "data": {"answer": "legacy answer", "usage": {"total_tokens": 9}}},
    ]
    for envelope in events:
        tracker = handle_event(envelope, renderer, tracker, verbose=True)
    text = out.getvalue()
    assert "turn started · legacy-model" in text
    assert "step 2" in text
    assert "→ calc" in text
    assert "← calc ok" in text
    assert "  2" in text
    assert "legacy " in text
    assert "— legacy-model · 2 steps · 9 tokens" in text
    assert tracker.terminal is True
    assert tracker.exit_code == 0

    out2, renderer2 = _renderer()
    waiting = handle_event(
        {
            "event": "awaiting_approval",
            "step_number": 3,
            "run_id": "run_legacy",
            "data": {"pending_tool_calls": [{"name": "shell"}]},
        },
        renderer2,
        TurnTracker(),
    )
    assert waiting.awaiting_approval is True
    assert waiting.approval["run_id"] == "run_legacy"
    assert "Approval required · run run_legacy" in out2.getvalue()

    out3, renderer3 = _renderer()
    assert handle_event({"event": "cancelled", "data": {"answer": "stopped"}}, renderer3, TurnTracker()).exit_code == 130
    assert handle_event({"event": "timeout", "data": {"answer": "too slow"}}, renderer3, TurnTracker()).exit_code == 1
    assert "too slow" in out3.getvalue()


def test_renderer_sessions_status_and_history_empty_states():
    out, renderer = _renderer()
    renderer.sessions([])
    renderer.pending_approvals([])
    renderer.status({"app": "Agent", "env": "test", "model": "m", "active_turns": {}, "pending_approvals": []})
    text = out.getvalue()
    assert "No sessions yet." in text
    assert "No pending approvals." in text
    assert "Active turns: 0" in text

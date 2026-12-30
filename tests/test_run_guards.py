"""Tests for raised step ceilings and stuck-loop guards in the agent loop."""
import asyncio
from typing import Any, Dict, List, Optional

import pytest
from pydantic import ValidationError

from app.api.routes.agent_shared import AgentRunRequest
from app.core.agent import AgentLoop
from app.core.run_guards import (
    DEFAULT_MAX_STEPS,
    MAX_STEPS_LIMIT,
    RunGuard,
    is_failed_tool_result,
)
from app.core.types import ToolExecutionRecord
from app.providers.base import (
    BaseProvider,
    ProviderMessage,
    ProviderResponse,
    ToolCall,
)
from app.scheduler.models import JobCreate


class ScriptedProvider(BaseProvider):
    default_model = "scripted-test-model"

    def __init__(self, responses: List[ProviderResponse]):
        self._responses = list(responses)

    async def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> ProviderResponse:
        if not self._responses:
            raise RuntimeError("ScriptedProvider ran out of responses")
        return self._responses.pop(0)


def tool_step(name: str = "ping", arguments: Optional[Dict[str, Any]] = None) -> ProviderResponse:
    return ProviderResponse(
        message=ProviderMessage(
            role="assistant",
            content=None,
            tool_calls=[
                ToolCall(
                    id=f"call_{name}_{abs(hash(str(arguments))) % 10000}",
                    name=name,
                    arguments=arguments or {},
                )
            ],
        ),
        model="scripted-test-model",
        finish_reason="tool_calls",
    )


def final_answer(text: str = "done") -> ProviderResponse:
    return ProviderResponse(
        message=ProviderMessage(role="assistant", content=text),
        model="scripted-test-model",
        finish_reason="stop",
    )


def test_repeated_tool_errors_stop_run():
    provider = ScriptedProvider(
        [tool_step("boom", {"attempt": n}) for n in range(10)]
    )

    async def failing_executor(tc: ToolCall) -> str:
        raise RuntimeError("disk offline")

    agent = AgentLoop(provider=provider, max_steps=50, tool_executor=failing_executor)
    result = asyncio.run(agent.run("retry forever"))

    assert result.stop_reason == "repeated_errors"
    assert result.total_steps == 5
    assert "consecutive steps failed" in result.answer


def test_error_string_tool_results_count_as_failures():
    provider = ScriptedProvider(
        [tool_step("read_file", {"path": f"missing_{n}.txt"}) for n in range(10)]
    )

    async def missing_executor(tc: ToolCall) -> str:
        return "Error: file not found"

    agent = AgentLoop(provider=provider, max_steps=50, tool_executor=missing_executor)
    result = asyncio.run(agent.run("read missing files"))

    assert result.stop_reason == "repeated_errors"
    assert result.total_steps == 5


def test_identical_tool_call_loop_stops_run():
    provider = ScriptedProvider([tool_step("ping", {"x": 1}) for _ in range(10)])

    async def ping_executor(tc: ToolCall) -> str:
        return "pong"

    agent = AgentLoop(provider=provider, max_steps=50, tool_executor=ping_executor)
    result = asyncio.run(agent.run("ping forever"))

    assert result.stop_reason == "stuck_loop"
    assert result.total_steps == 4
    assert "identical arguments" in result.answer


def test_error_streak_resets_after_successful_step():
    responses = [tool_step("flaky", {"n": n}) for n in range(4)]
    responses.append(tool_step("flaky", {"n": 99}))
    responses.append(final_answer())
    provider = ScriptedProvider(responses)

    async def flaky_executor(tc: ToolCall) -> str:
        if tc.arguments.get("n") == 99:
            return "ok"
        raise RuntimeError("temporary failure")

    agent = AgentLoop(provider=provider, max_steps=50, tool_executor=flaky_executor)
    result = asyncio.run(agent.run("recover after errors"))

    assert result.stop_reason == "final_answer"
    assert result.total_steps == 6


def test_smooth_run_can_exceed_old_20_step_ceiling():
    responses = [tool_step("ping", {"n": n}) for n in range(25)]
    responses.append(final_answer("all done"))
    provider = ScriptedProvider(responses)

    async def ping_executor(tc: ToolCall) -> str:
        return "pong"

    agent = AgentLoop(provider=provider, max_steps=DEFAULT_MAX_STEPS, tool_executor=ping_executor)
    result = asyncio.run(agent.run("long productive task"))

    assert result.stop_reason == "final_answer"
    assert result.total_steps == 26
    assert result.answer == "all done"


def test_malformed_json_streak_stops_run():
    responses = [
        ProviderResponse(
            message=ProviderMessage(
                role="assistant",
                content=None,
                tool_calls=[
                    ToolCall(
                        id=f"bad_{n}",
                        name="search",
                        arguments={"_raw_invalid_json": f"{{oops_{n}"},
                    )
                ],
            ),
            model="scripted-test-model",
            finish_reason="tool_calls",
        )
        for n in range(10)
    ]
    provider = ScriptedProvider(responses)
    agent = AgentLoop(provider=provider, max_steps=50)
    result = asyncio.run(agent.run("broken json forever"))

    assert result.stop_reason == "repeated_errors"
    assert result.total_steps == 5


def test_api_allows_long_runs_and_caps_absurd_steps():
    assert AgentRunRequest(prompt="x").max_steps == DEFAULT_MAX_STEPS
    assert AgentRunRequest(prompt="x", max_steps=MAX_STEPS_LIMIT).max_steps == MAX_STEPS_LIMIT
    with pytest.raises(ValidationError):
        AgentRunRequest(prompt="x", max_steps=MAX_STEPS_LIMIT + 1)
    assert JobCreate(name="j", prompt="p", interval_seconds=60, max_steps=200).max_steps == 200
    with pytest.raises(ValidationError):
        JobCreate(
            name="j",
            prompt="p",
            interval_seconds=60,
            max_steps=MAX_STEPS_LIMIT + 1,
        )


def test_run_guard_ignores_varying_calls():
    guard = RunGuard(max_consecutive_error_steps=3, max_repeated_tool_steps=2)
    calls = [
        ToolCall(id=f"c{n}", name="read_file", arguments={"path": f"{n}.txt"})
        for n in range(5)
    ]
    results = [ToolExecutionRecord(tool_call_id="c", name="read_file", output="ok")]
    assert is_failed_tool_result(results[0]) is False
    for call in calls:
        assert guard.observe([call], all_failed=False) is None

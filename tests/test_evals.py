"""Tests for the eval harness: suite loading, grading, running, and reports."""
import asyncio
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from app.core.agent import AgentLoop
from app.evals import (
    EvalReport,
    grade,
    load_suite,
    run_case,
    run_suite,
    select_cases,
)
from app.evals.models import EvalCase, EvalCheck, parse_check
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse


class ScriptedProvider(BaseProvider):
    """Provider that replays canned responses, like the M1 test double."""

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


class SlowProvider(BaseProvider):
    default_model = "slow-test-model"

    async def complete(self, messages, tools=None, model=None, **kwargs):
        await asyncio.sleep(5)
        raise AssertionError("should have timed out")


def answer(text: str, prompt_tokens: int = 10, completion_tokens: int = 5) -> ProviderResponse:
    return ProviderResponse(
        message=ProviderMessage(role="assistant", content=text),
        model="scripted-test-model",
        finish_reason="stop",
        usage={
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    )


def suite_file(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "suite.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def test_parse_check_shorthand_and_mapping():
    assert parse_check("contains: Paris") == EvalCheck(type="contains", value="Paris")
    assert parse_check("tool_called: calculator, list_dir").value == [
        "calculator",
        "list_dir",
    ]
    assert parse_check("max_steps: 3").value == 3
    assert parse_check("max_cost_usd: 0.05").value == 0.05
    assert parse_check({"type": "regex", "value": "^ok$"}).type == "regex"
    with pytest.raises(ValueError):
        parse_check("no-collon")
    with pytest.raises(ValueError):
        parse_check({"value": "x"})


def test_load_suite_roundtrip_and_duplicate_ids(tmp_path):
    path = suite_file(
        tmp_path,
        """
        name: demo
        model: test-model
        cases:
          - id: one
            prompt: Say hi
            tags: [smoke]
            checks:
              - contains: hi
              - max_steps: 2
        """,
    )
    suite = load_suite(path)
    assert suite.name == "demo"
    assert suite.model == "test-model"
    assert suite.cases[0].id == "one"
    assert suite.cases[0].checks[1].value == 2

    duplicate = suite_file(
        tmp_path,
        """
        name: dup
        cases:
          - id: same
            prompt: a
            checks: [contains: a]
          - id: same
            prompt: b
            checks: [contains: b]
        """,
    )
    with pytest.raises(ValueError):
        load_suite(duplicate)


def test_grade_reports_each_check():
    case = EvalCase(
        id="case",
        prompt="hi",
        checks=[
            EvalCheck(type="contains", value="5"),
            EvalCheck(type="regex", value=r"\b5\b"),
            EvalCheck(type="tool_called", value=["calculator"]),
            EvalCheck(type="tool_not_called", value="shell"),
            EvalCheck(type="stop_reason", value="final_answer"),
            EvalCheck(type="max_steps", value=2),
            EvalCheck(type="max_cost_usd", value=0.01),
        ],
    )
    outcome = grade(
        case,
        answer="The answer is 5.",
        stop_reason="final_answer",
        total_steps=2,
        tools_called=["calculator"],
        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        cost_usd=0.002,
    )
    assert outcome.passed is True
    assert len(outcome.checks) == 7
    assert outcome.total_tokens == 15
    assert outcome.to_dict()["tools_called"] == ["calculator"]


def test_grade_failures_are_explained():
    case = EvalCase(
        id="case",
        prompt="hi",
        checks=[
            EvalCheck(type="contains", value="Paris"),
            EvalCheck(type="tool_called", value=["calculator"]),
            EvalCheck(type="max_steps", value=1),
        ],
    )
    outcome = grade(
        case, answer="Berlin", stop_reason="max_steps", total_steps=3, tools_called=[]
    )
    assert outcome.passed is False
    details = {check.check: check.detail for check in outcome.checks}
    assert "missing from answer" in details["contains: Paris"]
    assert "missing tools: calculator" in details["tool_called: ['calculator']"]
    assert outcome.checks[2].detail == "3 steps used"


def test_grade_requires_checks_and_marks_errors():
    empty = grade(EvalCase(id="empty", prompt="x", checks=[]), answer="x")
    assert empty.passed is False
    assert empty.checks[0].detail == "case has no checks"

    failed = grade(
        EvalCase(id="err", prompt="x", checks=[EvalCheck(type="contains", value="x")]),
        error="boom",
    )
    assert failed.passed is False
    assert failed.checks[-1].detail == "boom"


def test_run_suite_with_scripted_provider(tmp_path):
    suite = load_suite(
        suite_file(
            tmp_path,
            """
            name: scripted
            cases:
              - id: hello
                prompt: Say hello
                checks: [contains: hello]
              - id: tokens
                prompt: Say five
                checks: [contains: five, max_steps: 1]
            """,
        )
    )

    async def factory(case: EvalCase) -> AgentLoop:
        text = "hello there" if case.id == "hello" else "the answer is five"
        return AgentLoop(
            provider=ScriptedProvider([answer(text)]), max_steps=case.max_steps
        )

    outcomes = asyncio.run(run_suite(suite, factory))
    report = EvalReport(suite_name=suite.name, outcomes=outcomes)
    assert report.passed == 2
    assert report.failed == 0
    assert report.pass_rate == 1.0
    assert outcomes[0].total_tokens == 15
    payload = report.to_dict()
    assert payload["passed"] == 2
    assert payload["cases"][0]["case_id"] == "hello"
    table = report.render_table()
    assert "hello" in table and "PASS" in table and "pass 2/2" in table


def test_run_case_reports_timeout():
    case = EvalCase(id="slow", prompt="wait", checks=[EvalCheck(type="contains", value="x")])

    async def factory(_case: EvalCase) -> AgentLoop:
        return AgentLoop(provider=SlowProvider(), max_steps=1)

    outcome = asyncio.run(run_case(case, factory, timeout_sec=0.05))
    assert outcome.passed is False
    assert "timed out" in outcome.error


def test_run_case_reports_provider_errors():
    case = EvalCase(id="broken", prompt="x", checks=[EvalCheck(type="contains", value="x")])

    async def factory(_case: EvalCase) -> AgentLoop:
        return AgentLoop(provider=ScriptedProvider([]), max_steps=1)

    outcome = asyncio.run(run_case(case, factory))
    assert outcome.passed is False
    assert "ScriptedProvider ran out of responses" in outcome.error


def test_select_cases_filters(tmp_path):
    suite = load_suite(
        suite_file(
            tmp_path,
            """
            name: filter
            cases:
              - id: a
                prompt: a
                tags: [math]
                checks: [contains: a]
              - id: b
                prompt: b
                tags: [math]
                checks: [contains: b]
              - id: c
                prompt: c
                tags: [time]
                checks: [contains: c]
            """,
        )
    )
    assert [case.id for case in select_cases(suite, limit=2)] == ["a", "b"]
    assert [case.id for case in select_cases(suite, tag="time")] == ["c"]
    assert [case.id for case in select_cases(suite, only=["b", "c"])] == ["b", "c"]


def test_cost_fn_is_applied():
    case = EvalCase(id="cost", prompt="x", checks=[EvalCheck(type="max_cost_usd", value=0.001)])

    async def factory(_case: EvalCase) -> AgentLoop:
        return AgentLoop(provider=ScriptedProvider([answer("ok")]), max_steps=1)

    outcome = asyncio.run(run_case(case, factory, cost_fn=lambda model, p, c: 0.0005))
    assert outcome.cost_usd == 0.0005
    assert outcome.passed is True

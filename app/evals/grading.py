"""Pass/fail grading of eval cases against a finished agent run."""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.evals.models import EvalCase, EvalCheck


@dataclass
class CheckOutcome:
    check: str
    passed: bool
    detail: str = ""


@dataclass
class EvalOutcome:
    case_id: str
    tags: List[str] = field(default_factory=list)
    passed: bool = False
    checks: List[CheckOutcome] = field(default_factory=list)
    answer: str = ""
    stop_reason: str = ""
    total_steps: int = 0
    tools_called: List[str] = field(default_factory=list)
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "tags": self.tags,
            "passed": self.passed,
            "error": self.error,
            "answer": self.answer,
            "stop_reason": self.stop_reason,
            "total_steps": self.total_steps,
            "tools_called": self.tools_called,
            "latency_ms": round(self.latency_ms, 1),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "checks": [
                {"check": c.check, "passed": c.passed, "detail": c.detail}
                for c in self.checks
            ],
        }


def _as_list(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    return [str(item) for item in (value or [])]


def _fail(check: EvalCheck, detail: str) -> CheckOutcome:
    return CheckOutcome(check=f"{check.type}: {check.value}", passed=False, detail=detail)


def evaluate_check(
    check: EvalCheck,
    *,
    answer: str,
    stop_reason: str,
    total_steps: int,
    tools_called: List[str],
    cost_usd: float,
) -> CheckOutcome:
    """Evaluate one check and explain the result in human terms."""
    label = f"{check.type}: {check.value}"
    haystack = answer or ""
    lowered = haystack.lower()

    if check.type == "contains":
        needle = str(check.value)
        passed = needle.lower() in lowered
        return CheckOutcome(label, passed, "found" if passed else "missing from answer")

    if check.type == "not_contains":
        needle = str(check.value)
        passed = needle.lower() not in lowered
        return CheckOutcome(
            label, passed, "absent" if passed else "unexpectedly present in answer"
        )

    if check.type == "regex":
        try:
            passed = re.search(str(check.value), haystack, re.I | re.S) is not None
        except re.error as exc:
            return _fail(check, f"invalid regex: {exc}")
        return CheckOutcome(
            label, passed, "pattern matched" if passed else "pattern not matched"
        )

    if check.type == "tool_called":
        wanted = _as_list(check.value)
        missing = [name for name in wanted if name not in tools_called]
        passed = bool(wanted) and not missing
        detail = "called" if passed else f"missing tools: {', '.join(missing) or '(none requested)'}"
        return CheckOutcome(label, passed, detail)

    if check.type == "tool_not_called":
        banned = _as_list(check.value)
        called = [name for name in banned if name in tools_called]
        return CheckOutcome(
            label, not called, "not called" if not called else f"called: {', '.join(called)}"
        )

    if check.type == "no_tool_calls":
        return CheckOutcome(
            label,
            not tools_called,
            "no tools" if not tools_called else f"called: {', '.join(tools_called)}",
        )

    if check.type == "stop_reason":
        allowed = _as_list(check.value) or ["final_answer"]
        passed = stop_reason in allowed
        return CheckOutcome(label, passed, f"stopped with {stop_reason or '(none)'}")

    if check.type == "max_steps":
        limit = int(check.value)
        passed = total_steps <= limit
        return CheckOutcome(label, passed, f"{total_steps} steps used")

    if check.type == "max_cost_usd":
        limit = float(check.value)
        passed = cost_usd <= limit
        return CheckOutcome(label, passed, f"${cost_usd:.6f} spent")

    return _fail(check, f"unknown check type {check.type}")


def grade(
    case: EvalCase,
    *,
    answer: str = "",
    stop_reason: str = "",
    total_steps: int = 0,
    tools_called: Optional[List[str]] = None,
    usage: Optional[Dict[str, int]] = None,
    latency_ms: float = 0.0,
    cost_usd: float = 0.0,
    error: Optional[str] = None,
) -> EvalOutcome:
    """Grade every check in a case; any failure (or error) fails the case."""
    usage = usage or {}
    tools = list(tools_called or [])
    checks = [
        evaluate_check(
            check,
            answer=answer,
            stop_reason=stop_reason,
            total_steps=total_steps,
            tools_called=tools,
            cost_usd=cost_usd,
        )
        for check in case.checks
    ]
    if error:
        checks.append(CheckOutcome(check="run: completed", passed=False, detail=error))
    elif not case.checks:
        checks.append(
            CheckOutcome(check="checks: declared", passed=False, detail="case has no checks")
        )
    return EvalOutcome(
        case_id=case.id,
        tags=list(case.tags),
        passed=bool(checks) and all(c.passed for c in checks) and not error,
        checks=checks,
        answer=answer,
        stop_reason=stop_reason,
        total_steps=total_steps,
        tools_called=tools,
        latency_ms=latency_ms,
        prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
        completion_tokens=int(usage.get("completion_tokens", 0) or 0),
        total_tokens=int(usage.get("total_tokens", 0) or 0),
        cost_usd=cost_usd,
        error=error,
    )

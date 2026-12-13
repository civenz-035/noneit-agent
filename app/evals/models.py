"""Eval suite definitions, check shorthand parsing, and YAML loading."""
import re
from pathlib import Path
from typing import Any, List, Literal, Optional

import yaml
from pydantic import BaseModel, Field

CheckType = Literal[
    "contains",
    "not_contains",
    "regex",
    "tool_called",
    "tool_not_called",
    "no_tool_calls",
    "stop_reason",
    "max_steps",
    "max_cost_usd",
]


class EvalCheck(BaseModel):
    """One assertion against a finished agent run."""

    type: CheckType
    value: Any = None


class EvalCase(BaseModel):
    """A single prompt plus the checks its run must satisfy."""

    id: str
    prompt: str
    checks: List[EvalCheck] = Field(default_factory=list)
    system_prompt: Optional[str] = None
    max_steps: int = 4
    temperature: float = 0.0
    max_tokens: int = 700
    tags: List[str] = Field(default_factory=list)


class EvalSuite(BaseModel):
    """An ordered collection of eval cases."""

    name: str
    description: str = ""
    model: Optional[str] = None
    cases: List[EvalCase] = Field(default_factory=list)


_SHORTHAND = re.compile(r"^\s*([a-z_]+)\s*:\s*(.+?)\s*$")


def parse_check(raw: Any) -> EvalCheck:
    """Parse a shorthand string ("regex: \\d+") or a mapping into an EvalCheck."""
    if isinstance(raw, str):
        match = _SHORTHAND.match(raw)
        if not match:
            if raw.strip() in {"no_tool_calls"}:
                return EvalCheck(type=raw.strip())  # type: ignore[arg-type]
            raise ValueError(f"Invalid check shorthand: {raw!r}")
        check_type = match.group(1)
        value: Any = match.group(2)
        if check_type in {"tool_called", "tool_not_called", "stop_reason"}:
            value = [part.strip() for part in value.split(",") if part.strip()]
        elif check_type in {"max_steps"}:
            value = int(value)
        elif check_type in {"max_cost_usd"}:
            value = float(value)
        return EvalCheck(type=check_type, value=value)
    if isinstance(raw, dict):
        if "type" not in raw:
            if len(raw) == 1:
                key, value = next(iter(raw.items()))
                rendered = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
                return parse_check(f"{key}: {rendered}")
            raise ValueError(f"Check is missing its type: {raw!r}")
        return EvalCheck(**raw)
    raise ValueError(f"Unsupported check: {raw!r}")


def load_suite(path: Path) -> EvalSuite:
    """Load an eval suite YAML file and validate it."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: suite file must contain a mapping")
    cases = []
    for raw_case in data.get("cases", []):
        if not isinstance(raw_case, dict):
            raise ValueError(f"{path}: each case must be a mapping")
        case = dict(raw_case)
        case["checks"] = [parse_check(c) for c in case.get("checks", [])]
        cases.append(EvalCase(**case))
    suite = EvalSuite(
        name=data.get("name") or Path(path).stem,
        description=data.get("description", ""),
        model=data.get("model"),
        cases=cases,
    )
    ids = [case.id for case in suite.cases]
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        raise ValueError(f"{path}: duplicate case ids: {', '.join(duplicates)}")
    return suite

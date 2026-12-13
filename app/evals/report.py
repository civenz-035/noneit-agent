"""Aggregate eval outcomes into a report the CLI and tests can print."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.evals.grading import EvalOutcome


@dataclass
class EvalReport:
    suite_name: str
    model: str = ""
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    outcomes: List[EvalOutcome] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.passed)

    @property
    def failed(self) -> int:
        return len(self.outcomes) - self.passed

    @property
    def pass_rate(self) -> float:
        if not self.outcomes:
            return 0.0
        return self.passed / len(self.outcomes)

    @property
    def total_cost_usd(self) -> float:
        return sum(outcome.cost_usd for outcome in self.outcomes)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suite": self.suite_name,
            "model": self.model,
            "started_at": self.started_at,
            "total": len(self.outcomes),
            "passed": self.passed,
            "failed": self.failed,
            "pass_rate": round(self.pass_rate, 4),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "latency_ms_avg": round(
                sum(o.latency_ms for o in self.outcomes) / len(self.outcomes), 1
            )
            if self.outcomes
            else 0.0,
            "cases": [outcome.to_dict() for outcome in self.outcomes],
        }

    def render_table(self) -> str:
        """One line per case, then every failed check with its detail."""
        lines = [
            f"suite: {self.suite_name}"
            + (f"  model: {self.model}" if self.model else "")
            + f"  pass {self.passed}/{len(self.outcomes)} ({self.pass_rate:.0%})"
            + (f"  cost ${self.total_cost_usd:.4f}" if self.total_cost_usd else "")
        ]
        header = f"{'case':32} {'ok':3} {'sec':>6} {'tok':>7}  tools"
        lines.append(header)
        lines.append("-" * len(header))
        for outcome in self.outcomes:
            mark = "PASS" if outcome.passed else "FAIL"
            tools = ",".join(outcome.tools_called) or "-"
            if len(tools) > 40:
                tools = tools[:37] + "..."
            lines.append(
                f"{outcome.case_id:32} {mark:3} {outcome.latency_ms / 1000.0:6.1f} "
                f"{outcome.total_tokens:7d}  {tools}"
            )
        failures = [o for o in self.outcomes if not o.passed]
        if failures:
            lines.append("")
            lines.append("failures:")
            for outcome in failures:
                for check in outcome.checks:
                    if not check.passed:
                        lines.append(f"  {outcome.case_id}: {check.check} -> {check.detail}")
        return "\n".join(lines)

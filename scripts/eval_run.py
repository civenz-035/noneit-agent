#!/usr/bin/env python
"""Run an eval suite against the live model and print pass rate, latency and tokens.

Usage:
    python scripts/eval_run.py evals/smoke.yaml
    python scripts/eval_run.py evals/smoke.yaml --limit 5 --case math-addition
    python scripts/eval_run.py evals/smoke.yaml --json evals/last-run.json --min-pass-rate 0.8

Exits 0 when the pass rate meets --min-pass-rate, 1 otherwise.
"""
import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.core.agent import DEFAULT_SYSTEM_PROMPT, AgentLoop  # noqa: E402
from app.evals.models import EvalCase, load_suite  # noqa: E402
from app.evals.report import EvalReport  # noqa: E402
from app.evals.runner import run_suite, select_cases  # noqa: E402
from app.memory.long_term import SQLiteMemoryStore  # noqa: E402
from app.providers.bedrock_mantle import BedrockMantleProvider  # noqa: E402
from app.security.policy import RiskLevel, SecurityPolicy  # noqa: E402
from app.tools.builtin import create_default_registry  # noqa: E402


def build_factory(args, memory_store: SQLiteMemoryStore):
    settings = get_settings()

    async def factory(case: EvalCase) -> AgentLoop:
        provider = BedrockMantleProvider(default_model=args.model)
        registry = create_default_registry(
            memory_store=memory_store, session_id=f"eval-{case.id}"
        )
        policy = SecurityPolicy()

        def risk_lookup(name: str) -> RiskLevel:
            tool = registry.get(name)
            return tool.risk_level if tool is not None else RiskLevel.READ_ONLY

        return AgentLoop(
            provider=provider,
            system_prompt=case.system_prompt or DEFAULT_SYSTEM_PROMPT,
            workspace_context=f"Workspace root: {settings.workspace_root}",
            max_steps=case.max_steps,
            tools=registry.to_openai_tools(),
            tool_executor=registry.execute,
            security_policy=policy,
            tool_risk_lookup=risk_lookup,
            session_id=f"eval-{case.id}",
        )

    return factory


def main() -> int:
    parser = argparse.ArgumentParser(description="Run an eval suite.")
    parser.add_argument("suite", help="Path to a suite YAML file, e.g. evals/smoke.yaml")
    parser.add_argument("--model", help="Override the configured model name")
    parser.add_argument("--limit", type=int, help="Run only the first N cases")
    parser.add_argument(
        "--case", action="append", dest="cases", help="Run only this case id (repeatable)"
    )
    parser.add_argument("--tag", help="Run only cases carrying this tag")
    parser.add_argument("--timeout", type=float, default=180.0, help="Per-case timeout in seconds")
    parser.add_argument("--json", dest="json_path", help="Write the full report as JSON here")
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        default=0.0,
        help="Exit non-zero when the pass rate is below this (0.0-1.0)",
    )
    args = parser.parse_args()

    suite = load_suite(args.suite)
    cases = select_cases(suite, limit=args.limit, only=args.cases, tag=args.tag)
    if not cases:
        print("No cases selected.", file=sys.stderr)
        return 2

    cost_fn = None
    try:
        from app.observability.cost import estimate_cost

        cost_fn = lambda model, prompt, completion: estimate_cost(  # noqa: E731
            model, prompt, completion
        )
    except Exception:  # pragma: no cover - cost module is optional
        cost_fn = None

    with tempfile.TemporaryDirectory(prefix="pa-eval-") as tmp:
        memory_store = SQLiteMemoryStore(db_path=Path(tmp) / "memory.db")
        report = EvalReport(
            suite_name=suite.name,
            model=args.model or get_settings().model_name,
        )
        report.outcomes = asyncio.run(
            run_suite(
                suite,
                build_factory(args, memory_store),
                cases=cases,
                timeout_sec=args.timeout,
                cost_fn=cost_fn,
            )
        )

    print(report.render_table())
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nwrote {args.json_path}")
    return 0 if report.pass_rate >= args.min_pass_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())

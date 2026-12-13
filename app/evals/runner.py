"""Run eval suites through an AgentLoop and grade each case."""
import asyncio
import time
from typing import Awaitable, Callable, List, Optional, Sequence

from app.core.agent import AgentLoop
from app.evals.grading import EvalOutcome, grade
from app.evals.models import EvalCase, EvalSuite

AgentFactory = Callable[[EvalCase], Awaitable[AgentLoop]]
CostFn = Callable[[str, int, int], float]


async def _close_provider(agent: AgentLoop) -> None:
    exit_fn = getattr(agent.provider, "__aexit__", None)
    if exit_fn is None:
        return
    try:  # pragma: no cover - best-effort cleanup
        await exit_fn(None, None, None)
    except Exception:
        pass


async def _execute(case: EvalCase, agent_factory: AgentFactory):
    agent = await agent_factory(case)
    try:
        return await agent.run(
            user_input=case.prompt,
            temperature=case.temperature,
            max_tokens=case.max_tokens,
        )
    finally:
        await _close_provider(agent)


async def run_case(
    case: EvalCase,
    agent_factory: AgentFactory,
    *,
    timeout_sec: float = 180.0,
    cost_fn: Optional[CostFn] = None,
) -> EvalOutcome:
    """Execute one eval case and grade its result, never raising."""
    started = time.perf_counter()
    task = asyncio.ensure_future(_execute(case, agent_factory))
    done, _pending = await asyncio.wait({task}, timeout=timeout_sec)
    if not done:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return grade(case, error=f"timed out after {timeout_sec:.0f}s")
    try:
        result = task.result()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        return grade(case, error=f"{type(exc).__name__}: {exc}")

    latency_ms = (time.perf_counter() - started) * 1000.0
    tools_called = [call.name for step in result.steps for call in step.tool_calls]
    usage = result.usage or {}
    cost = 0.0
    if cost_fn is not None:
        try:
            cost = float(
                cost_fn(
                    result.model,
                    int(usage.get("prompt_tokens", 0) or 0),
                    int(usage.get("completion_tokens", 0) or 0),
                )
            )
        except Exception:
            cost = 0.0
    return grade(
        case,
        answer=result.answer,
        stop_reason=result.stop_reason,
        total_steps=result.total_steps,
        tools_called=tools_called,
        usage=usage,
        latency_ms=latency_ms,
        cost_usd=cost,
    )


def select_cases(
    suite: EvalSuite,
    *,
    limit: Optional[int] = None,
    only: Optional[Sequence[str]] = None,
    tag: Optional[str] = None,
) -> List[EvalCase]:
    """Filter a suite by case id, tag, or a leading slice of cases."""
    cases = list(suite.cases)
    if only:
        wanted = set(only)
        cases = [case for case in cases if case.id in wanted]
    if tag:
        cases = [case for case in cases if tag in case.tags]
    if limit is not None:
        cases = cases[:limit]
    return cases


async def run_suite(
    suite: EvalSuite,
    agent_factory: AgentFactory,
    *,
    cases: Optional[Sequence[EvalCase]] = None,
    timeout_sec: float = 180.0,
    cost_fn: Optional[CostFn] = None,
) -> List[EvalOutcome]:
    """Run cases sequentially (one provider call at a time) and grade them."""
    outcomes: List[EvalOutcome] = []
    for case in cases if cases is not None else suite.cases:
        outcomes.append(
            await run_case(
                case, agent_factory, timeout_sec=timeout_sec, cost_fn=cost_fn
            )
        )
    return outcomes

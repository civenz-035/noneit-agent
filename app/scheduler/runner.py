"""Scheduler runner: fires due jobs once per slot, runs the agent, records results."""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from app.channels import OutboundMessage, default_channel_registry
from app.config import AppSettings, get_settings
from app.core.agent import AgentLoop, DEFAULT_SYSTEM_PROMPT
from app.observability.cost import build_run_budget, check_day_budget, CostLedger
from app.scheduler.cron import next_run_iso
from app.scheduler.models import ScheduleJob, utc_now_iso
from app.scheduler.store import SQLiteJobStore
from app.security.policy import RiskLevel, SecurityPolicy

logger = logging.getLogger(__name__)

AgentFactory = Callable[[ScheduleJob], Awaitable[Tuple[AgentLoop, Any]]]

SCHEDULED_JOB_PROMPT = (
    DEFAULT_SYSTEM_PROMPT
    + "\n\nYou are running a scheduled job without a human watching. Be concise, "
    "use tools when they help, and never wait for approval: if an action needs "
    "approval, explain what you would do instead and finish."
)


async def _default_agent_factory(job: ScheduleJob) -> Tuple[AgentLoop, Any]:
    from app.providers.bedrock_mantle import BedrockMantleProvider
    from app.tools.builtin import create_default_registry
    from app.skills import SkillRegistry
    from app.memory import ContextManager, SQLiteMemoryStore
    from app.observability.tracer import SQLiteTraceStore
    from app.observability import RetryPolicy
    from app.api.routes.agent_shared import _build_risk_lookup, _prepare_runtime_registry
    from app.api.routes.workspace_shared import resolve_session_workspace_context
    from app.workspace import get_shared_ssh_pool

    settings = get_settings()
    provider = BedrockMantleProvider()
    await provider.__aenter__()

    # Initialize runtime context components
    memory_store = SQLiteMemoryStore()
    skill_registry = SkillRegistry()
    session_id = job.session_id or f"scheduler-{job.id}"
    workspace_backend, effective_workspace_context = (
        resolve_session_workspace_context(
            session_id,
            pool=get_shared_ssh_pool(),
        )
    )
    registry, mcp_manager = await _prepare_runtime_registry(
        memory_store=memory_store,
        session_id=session_id,
        skill_registry=skill_registry,
        workspace_backend=workspace_backend,
    )
    context_mgr = ContextManager()
    trace_store = SQLiteTraceStore()

    def risk_lookup(name: str) -> RiskLevel:
        tool = registry.get(name)
        return tool.risk_level if tool is not None else RiskLevel.READ_ONLY

    # Build memory context from store
    from app.api.routes.agent_shared import _build_memory_context
    effective_memory_context = await _build_memory_context(
        job.prompt, "", memory_store
    )

    # Build skills context
    skills_context = skill_registry.format_index_for_context(prompt=job.prompt)

    agent = AgentLoop(
        provider=provider,
        system_prompt=SCHEDULED_JOB_PROMPT,
        workspace_context=effective_workspace_context,
        memory_context=effective_memory_context,
        skills_context=skills_context,
        max_steps=job.max_steps,
        tools=registry.to_openai_tools(),
        tool_executor=registry.execute,
        context_manager=context_mgr,
        security_policy=SecurityPolicy.from_settings(),
        tool_risk_lookup=risk_lookup,
        retry_policy=RetryPolicy(),
        trace_store=trace_store,
        session_id=session_id,
        budget_guard=build_run_budget(settings),
    )
    # Store mcp_manager for cleanup by attaching to agent or returning with provider
    # We'll attach it to the agent object for cleanup in the finally block
    agent._mcp_manager = mcp_manager  # type: ignore
    return agent, provider


class SchedulerRunner:
    """Poll due jobs and execute each job+slot at most once."""

    def __init__(
        self,
        store: Optional[SQLiteJobStore] = None,
        settings: Optional[AppSettings] = None,
        agent_factory: Optional[AgentFactory] = None,
        channels=None,
        job_timeout_sec: float = 300.0,
    ) -> None:
        self.store = store or SQLiteJobStore()
        self.settings = settings or get_settings()
        self.agent_factory = agent_factory or _default_agent_factory
        self.channels = channels or default_channel_registry()
        self.job_timeout_sec = job_timeout_sec
        self._stop_event: Optional[asyncio.Event] = None
        self._task: Optional[asyncio.Task] = None

    def compute_next(self, job: ScheduleJob, after: Optional[datetime] = None) -> str:
        return next_run_iso(
            job.cron,
            job.interval_seconds,
            after=after,
            tz_offset_hours=self.settings.scheduler_utc_offset_hours,
        )

    async def run_job(
        self, job: ScheduleJob, slot: Optional[str] = None, reschedule: bool = True
    ) -> Dict[str, Any]:
        slot = slot or utc_now_iso()
        if not self.store.claim_slot(job.id, slot):
            return {"job_id": job.id, "slot": slot, "status": "duplicate"}
        decision = check_day_budget(CostLedger())
        if not decision.allowed:
            self.store.finish_run(job.id, slot, status="budget_blocked", error=decision.reason)
            retry_at = (
                job.next_run_at
                if job.one_shot or not reschedule
                else self.compute_next(job)
            )
            self.store.set_state(
                job.id,
                last_run_at=utc_now_iso(),
                last_status="budget_blocked",
                last_error=decision.reason,
                next_run_at=retry_at,
            )
            return {"job_id": job.id, "slot": slot, "status": "budget_blocked"}

        from app.core.session_coordinator import SessionBusyError, get_session_coordinator
        from app.core.shared_turn import TurnOutcome

        session_id = job.session_id or f"scheduler-{job.id}"
        holder: Dict[str, Any] = {
            "status": "error",
            "answer": None,
            "error": None,
            "trace_id": None,
        }
        budget_guard = build_run_budget(self.settings)

        async def _runner(turn) -> Any:
            status_value, answer_value, error_value, trace_value = (
                await self._execute_job(job, session_id, budget_guard)
            )
            holder.update(
                status=status_value,
                answer=answer_value,
                error=error_value,
                trace_id=trace_value,
            )
            if status_value == "error":
                return TurnOutcome(
                    "turn_error", {"detail": error_value or "scheduled job failed"}
                )
            if status_value == "timeout":
                return TurnOutcome(
                    "turn_complete",
                    {
                        "stop_reason": "timeout",
                        "detail": error_value,
                        "answer": None,
                    },
                )
            return TurnOutcome(
                "turn_complete",
                {
                    "stop_reason": status_value,
                    "answer": answer_value,
                    "error": error_value,
                    "trace_id": trace_value,
                    "job_id": job.id,
                },
            )

        coordinator = get_session_coordinator()
        try:
            turn = await coordinator.start_turn(
                session_id=session_id,
                source="scheduler",
                runner=_runner,
                pre_events=[
                    (
                        "user_message",
                        {
                            "content": job.prompt,
                            "source": "scheduler",
                            "job_id": job.id,
                            "scheduled": True,
                        },
                    )
                ],
            )
        except SessionBusyError as exc:
            holder["status"] = "session_busy"
            holder["error"] = (
                f"session is busy with turn {exc.active.turn_id}; job skipped"
            )
        else:
            try:
                await asyncio.shield(turn.task)
            except asyncio.CancelledError:
                holder["status"] = "cancelled"
                holder["error"] = "scheduled job cancelled"

        status = holder["status"]
        answer = holder["answer"]
        error = holder["error"]
        trace_id = holder["trace_id"]

        finished = utc_now_iso()
        if reschedule and job.one_shot:
            next_run = None
        elif reschedule:
            next_run = self.compute_next(job)
        else:
            next_run = job.next_run_at
        self.store.finish_run(
            job.id, slot, status=status, answer=answer, error=error, trace_id=trace_id
        )
        self.store.set_state(
            job.id,
            last_run_at=finished,
            last_status=status,
            last_error=error,
            next_run_at=next_run,
        )
        if reschedule and job.one_shot:
            self.store.update(job.id, {"enabled": False})
        return {
            "job_id": job.id,
            "slot": slot,
            "status": status,
            "answer": answer,
            "error": error,
            "trace_id": trace_id,
            "next_run_at": next_run,
        }

    async def _execute_job(
        self, job: ScheduleJob, session_id: str, budget_guard: Any
    ) -> Tuple[str, Optional[str], Optional[str], Optional[str]]:
        status = "error"
        answer: Optional[str] = None
        error: Optional[str] = None
        trace_id: Optional[str] = None
        agent = None
        provider = None
        ledger = CostLedger()
        try:
            agent, provider = await self.agent_factory(job)
            result = await asyncio.wait_for(
                agent.run(user_input=job.prompt), timeout=self.job_timeout_sec
            )
            status = result.stop_reason
            answer = result.answer
            trace_id = result.trace_id
            ledger.record(
                trace_id=trace_id,
                session_id=session_id,
                model=result.model,
                usage=result.usage,
                cost_usd=budget_guard.cost_usd if hasattr(budget_guard, "cost_usd") else 0.0,
            )
            if job.session_id and answer is not None:
                try:
                    from app.memory.store import SQLiteSessionStore

                    SQLiteSessionStore().append_messages(
                        session_id,
                        [
                            {"role": "user", "content": job.prompt},
                            {"role": "assistant", "content": answer},
                        ],
                    )
                except Exception:  # pragma: no cover - history is best effort
                    logger.exception("scheduled job %s failed to persist history", job.id)
            delivery_error = await self._deliver(job, result.answer)
            if delivery_error:
                error = delivery_error
        except asyncio.TimeoutError:
            status = "timeout"
            error = f"job timed out after {self.job_timeout_sec:.0f}s"
        except asyncio.CancelledError:
            status = "cancelled"
            error = "job cancelled"
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            logger.exception("scheduled job %s failed", job.id)
        finally:
            if agent is not None:
                mcp_manager = getattr(agent, "_mcp_manager", None)  # type: ignore
                if mcp_manager is not None:
                    try:
                        await mcp_manager.close_all()
                    except Exception:  # pragma: no cover - best effort
                        pass
            exit_fn = getattr(provider, "__aexit__", None)
            if exit_fn is not None:
                try:
                    await exit_fn(None, None, None)
                except Exception:  # pragma: no cover - best effort
                    pass
        return status, answer, error, trace_id

    async def _deliver(self, job: ScheduleJob, text: str) -> Optional[str]:
        if not (job.channel and job.recipient):
            return None
        adapter = self.channels.get(job.channel)
        if adapter is None:
            return f"unknown channel '{job.channel}'"
        try:
            await adapter.send_message(OutboundMessage(chat_id=job.recipient, text=text))
        except Exception as exc:
            return f"delivery to {job.channel} failed: {type(exc).__name__}: {exc}"
        return None

    async def run_due(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        now_iso = (now or datetime.now(timezone.utc)).isoformat()
        results = []
        for job in self.store.due(now_iso):
            results.append(await self.run_job(job, slot=job.next_run_at or now_iso))
        return results

    async def start(self) -> None:
        """Poll forever until stop() is called."""
        self._stop_event = asyncio.Event()
        logger.info("scheduler started (poll %ss)", self.settings.scheduler_poll_sec)
        while not self._stop_event.is_set():
            try:
                await self.run_due()
            except Exception:  # pragma: no cover - keep polling
                logger.exception("scheduler poll failed")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.settings.scheduler_poll_sec
                )
            except asyncio.TimeoutError:
                pass
        logger.info("scheduler stopped")

    def start_background(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.ensure_future(self.start())

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
            self._task = None


_runner: Optional[SchedulerRunner] = None


def get_scheduler_runner() -> SchedulerRunner:
    """Process-wide runner so API run-now and the poll loop share state."""
    global _runner
    if _runner is None:
        _runner = SchedulerRunner()
    return _runner

"""Run entry points for AgentLoop: provider step, streaming, run and resume."""
import asyncio
import time
from typing import Any, AsyncIterator, Dict, List, Optional
from uuid import uuid4

from app.core.steer_queue import get_steer_queue
from app.core.types import (
    AgentEvent,
    AgentResult,
    AgentStep,
    ToolExecutionRecord,
)
from app.observability.retry import with_retry
from app.observability.tracer import StepTrace
from app.providers.base import ProviderResponse, ToolCall
from app.core.run_guards import is_failed_tool_result


class AgentRunMixin:
    """Methods of AgentLoop that start or resume a run."""

    async def _drain_steer_messages(
        self, run_id: str, messages: List[Dict[str, Any]], step_num: int
    ) -> bool:
        """Drain any queued steer messages and inject them into messages.

        Returns True if any messages were injected.
        """
        steer_queue = get_steer_queue()
        steer_messages = await steer_queue.drain(run_id)
        if not steer_messages:
            return False

        combined = "\n\n".join(
            f"[Steering instruction {i+1}]: {text}"
            for i, text in enumerate(steer_messages)
        )
        messages.append(
            {
                "role": "user",
                "content": f"[Mid-run steering instruction]\n\n{combined}",
            }
        )
        await self._emit(
            "steer_applied",
            step_number=step_num,
            text=combined,
            count=len(steer_messages),
        )
        return True

    async def _complete_step(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str],
        temperature: float,
        max_tokens: int,
        step_num: int,
    ) -> "ProviderResponse":
        """Call the provider, forwarding text tokens when live events are enabled."""
        # Drain any queued steering messages before the LLM call
        if self.run_id:
            await self._drain_steer_messages(self.run_id, messages, step_num)

        stream_method = getattr(self.provider, "complete_stream", None)
        if self.on_event is None or stream_method is None:
            return await with_retry(
                lambda: self.provider.complete(
                    messages=messages,
                    tools=self.tools,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ),
                policy=self.retry_policy,
            )

        emitted = {"any": False}

        async def _forward(text: str) -> None:
            if not text:
                return
            emitted["any"] = True
            await self._emit("token", step_number=step_num, text=text)

        try:
            return await stream_method(
                messages=messages,
                tools=self.tools,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                on_delta=_forward,
            )
        except Exception:
            # A failed stream cannot be replayed without duplicating text.
            # Fall back only when nothing reached the user yet.
            if emitted["any"]:
                raise
            return await with_retry(
                lambda: self.provider.complete(
                    messages=messages,
                    tools=self.tools,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ),
                policy=self.retry_policy,
            )

    async def _finalize_stop(
        self,
        *,
        event_name: str,
        stop_reason: str,
        answer: str,
        trace_id: str,
        model: str,
        total_steps: int,
        run_start: float,
        step_traces: List[StepTrace],
        steps: List[AgentStep],
        messages: List[Dict[str, Any]],
        run_id: str,
        include_stop_reason: bool = False,
        run_guard_state: Optional[Dict[str, Any]] = None,
    ) -> AgentResult:
        """Trace and emit a run that ended on a stop condition."""
        # Always clear any pending steer messages on run completion
        await get_steer_queue().clear(run_id)

        # Auto-populate run_guard_state if not provided
        if run_guard_state is None and hasattr(self, 'run_guard'):
            run_guard_state = self.run_guard.to_state()
            
        usage = self._finalize_trace(
            trace_id, model, stop_reason, total_steps, run_start, step_traces
        )
        result = AgentResult(
            answer=answer,
            stop_reason=stop_reason,
            total_steps=total_steps,
            model=model,
            run_id=run_id,
            trace_id=trace_id,
            usage=usage,
            steps=steps,
            messages=messages,
            run_guard_state=run_guard_state,
        )
        payload: Dict[str, Any] = {
            "answer": answer,
            "run_id": run_id,
            "trace_id": trace_id,
            "usage": usage,
        }
        if include_stop_reason:
            payload["stop_reason"] = stop_reason
        await self._emit(event_name, step_number=total_steps, **payload)
        return result

    async def _check_run_cost_and_emit_warning(
        self,
        step_cost: float,
        step_num: int,
        assistant_msg: Any,
        llm_latency_ms: float,
        p_tok: int,
        c_tok: int,
        t_tok: int,
        steps: List[AgentStep],
        step_traces: List[StepTrace],
        trace_id: str,
        run_start: float,
        run_id: str,
        last_model: str,
        max_run_cost_usd: Optional[float],
        cost_warn_ratio: float,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[AgentResult]:
        """
        Check run cost and emit warning if needed.
        Returns AgentResult if run should stop due to budget exceeded, None otherwise.
        """
        if max_run_cost_usd is None:
            return None
            
        # Accumulate cost
        decision = self.run_guard.accumulate_cost(step_cost)
        if decision is not None:
            cost_reason, cost_message = decision
            if cost_reason == "cost_warning":
                # Emit warning event but continue
                await self._emit(
                    "cost_warning",
                    step_number=step_num,
                    message=cost_message,
                    accumulated_cost=self.run_guard.accumulated_cost_usd,
                    max_run_cost=self.run_guard.max_run_cost_usd,
                )
            elif cost_reason == "budget_exceeded":
                # Stop the run
                steps.append(
                    AgentStep(
                        step_number=step_num,
                        assistant_content=assistant_msg.content,
                    )
                )
                step_traces.append(
                    StepTrace(
                        step_number=step_num,
                        llm_latency_ms=llm_latency_ms,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=t_tok,
                    )
                )
                answer = (
                    f"{assistant_msg.content}\n\n{cost_message}"
                    if assistant_msg.content
                    else cost_message
                )
                return await self._finalize_stop(
                    event_name="final_answer",
                    stop_reason="budget_exceeded",
                    answer=answer,
                    trace_id=trace_id,
                    model=last_model,
                    total_steps=step_num,
                    run_start=run_start,
                    step_traces=step_traces,
                    steps=steps,
                    messages=messages,
                    run_id=run_id,
                    include_stop_reason=True,
                )
        return None

    async def _guard_stop_result(
        self,
        tool_calls: List[ToolCall],
        results: List[ToolExecutionRecord],
        *,
        trace_id: str,
        last_model: str,
        step_num: int,
        run_start: float,
        step_traces: List[StepTrace],
        steps: List[AgentStep],
        messages: List[Dict[str, Any]],
        run_id: str,
    ) -> Optional[AgentResult]:
        """Return a stopped result when the run guard detects a stuck loop."""
        all_failed = bool(results) and all(
            is_failed_tool_result(record) for record in results
        )
        decision = self.run_guard.observe(tool_calls, all_failed=all_failed)
        if decision is None:
            return None
        stop_reason, answer = decision
        return await self._finalize_stop(
            event_name="final_answer",
            stop_reason=stop_reason,
            answer=answer,
            trace_id=trace_id,
            model=last_model,
            total_steps=step_num,
            run_start=run_start,
            step_traces=step_traces,
            steps=steps,
            messages=messages,
            run_id=run_id,
            include_stop_reason=True,
            run_guard_state=self.run_guard.to_state(),
        )

    async def run_stream(
        self,
        user_input: str,
        history: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        user_content: Optional[Any] = None,
    ) -> AsyncIterator[AgentEvent]:
        """Run the agent loop while yielding live AgentEvents as they occur."""
        queue: asyncio.Queue = asyncio.Queue()
        previous_handler = self.on_event

        async def _enqueue(ev: AgentEvent) -> None:
            await queue.put(ev)
            if previous_handler is not None:
                await previous_handler(ev)

        self.on_event = _enqueue

        async def _worker() -> AgentResult:
            try:
                return await self.run(
                    user_input=user_input,
                    history=history,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    user_content=user_content,
                )
            except Exception as exc:
                await queue.put(
                    AgentEvent(event="error", step_number=0, data={"detail": str(exc)})
                )
                raise
            finally:
                await queue.put(None)

        task = asyncio.create_task(_worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
            await task
        finally:
            self.on_event = previous_handler

    async def run(
        self,
        user_input: str,
        history: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        user_content: Optional[Any] = None,
    ) -> AgentResult:
        """Execute the agent loop until final answer, approval pause, or max_steps."""
        prepared_history = await self.context_manager.summarize_history(
            self.provider, history or [], model=model
        )
        summary_parts = [
            str(message.get("content", ""))
            for message in prepared_history
            if message.get("role") == "system"
            and str(message.get("content", "")).startswith("Earlier conversation summary:")
        ]
        prepared_history = [
            message for message in prepared_history if message.get("role") != "system"
        ]
        self.context_history_count = len(prepared_history)
        messages: List[Dict[str, Any]] = [
            {
                "role": "system",
                "content": self.context_manager.assemble_system_prompt(
                    self._core_rules(),
                    workspace_context=self.workspace_context,
                    memory=self.memory_context,
                    conversation_summary="\n".join(summary_parts),
                    skills_context=self.skills_context,
                ),
            }
        ]
        if prepared_history:
            messages.extend(prepared_history)
        messages.append(
            {"role": "user", "content": user_content if user_content is not None else user_input}
        )

        return await self._run_steps(
            start_step=1,
            messages=messages,
            steps=[],
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    async def resume(
        self,
        messages: List[Dict[str, Any]],
        pending_tool_calls: List[ToolCall],
        steps: List[AgentStep],
        current_step: int,
        approved: bool,
        reason: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> AgentResult:
        """Resume a paused AgentLoop after human approval or rejection."""
        working_messages = [dict(m) for m in messages]
        working_steps = list(steps)

        if approved:
            step_record = await self._execute_tool_batch(
                step_num=current_step,
                tool_calls=pending_tool_calls,
                messages=working_messages,
            )
            # Observe the resumed tool batch immediately for error/repeat counting
            all_failed = bool(step_record.tool_results) and all(
                is_failed_tool_result(record) for record in step_record.tool_results
            )
            decision = self.run_guard.observe(pending_tool_calls, all_failed=all_failed)
            if decision is not None:
                stop_reason, answer = decision
                # Create a minimal step trace for this immediate stop
                step_trace = StepTrace(
                    step_number=current_step,
                )
                return await self._finalize_stop(
                    event_name="final_answer",
                    stop_reason=stop_reason,
                    answer=answer,
                    trace_id=uuid4().hex,  # Generate a new trace_id for this immediate stop
                    model=model or getattr(self.provider, 'default_model', 'unknown'),
                    total_steps=current_step,
                    run_start=time.perf_counter(),
                    step_traces=[step_trace],
                    steps=working_steps,
                    messages=working_messages,
                    run_id=self.run_id or uuid4().hex,
                    include_stop_reason=True,
                    run_guard_state=self.run_guard.to_state(),
                )
        else:
            rejection_text = (
                f"Action rejected by user: {reason or 'User denied permission.'}"
            )
            records: List[ToolExecutionRecord] = []
            for tc in pending_tool_calls:
                records.append(
                    ToolExecutionRecord(
                        tool_call_id=tc.id,
                        name=tc.name,
                        output=rejection_text,
                        is_error=True,
                    )
                )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": rejection_text,
                    }
                )
            step_record = AgentStep(
                step_number=current_step,
                tool_calls=pending_tool_calls,
                tool_results=records,
            )
            # Observe the resumed tool batch immediately for error/repeat counting
            # Rejected tools are considered failed
            decision = self.run_guard.observe(pending_tool_calls, all_failed=True)
            if decision is not None:
                stop_reason, answer = decision
                # Create a minimal step trace for this immediate stop
                step_trace = StepTrace(
                    step_number=current_step,
                )
                return await self._finalize_stop(
                    event_name="final_answer",
                    stop_reason=stop_reason,
                    answer=answer,
                    trace_id=uuid4().hex,  # Generate a new trace_id for this immediate stop
                    model=model or getattr(self.provider, 'default_model', 'unknown'),
                    total_steps=current_step,
                    run_start=time.perf_counter(),
                    step_traces=[step_trace],
                    steps=working_steps,
                    messages=working_messages,
                    run_id=self.run_id or uuid4().hex,
                    include_stop_reason=True,
                    run_guard_state=self.run_guard.to_state(),
                )

        working_steps.append(step_record)

        return await self._run_steps(
            start_step=current_step + 1,
            messages=working_messages,
            steps=working_steps,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

"""Run entry points for AgentLoop: provider step, streaming, run and resume."""
import asyncio
from typing import Any, AsyncIterator, Dict, List, Optional

from app.core.types import (
    AgentEvent,
    AgentResult,
    AgentStep,
    ToolExecutionRecord,
)
from app.observability.retry import with_retry
from app.providers.base import ProviderResponse, ToolCall


class AgentRunMixin:
    """Methods of AgentLoop that start or resume a run."""

    async def _complete_step(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str],
        temperature: float,
        max_tokens: int,
        step_num: int,
    ) -> "ProviderResponse":
        """Call the provider, forwarding text tokens when live events are enabled."""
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

        working_steps.append(step_record)

        return await self._run_steps(
            start_step=current_step + 1,
            messages=working_messages,
            steps=working_steps,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

"""Detached turn runners for the shared multi-client session API."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.api.routes import agent_shared as shared
from app.commands import CommandRegistry
from app.commands.settings import resolve_thinking_level, thinking_effort
from app.core.agent import AgentLoop
from app.core.session_coordinator import TurnOutcome, TurnState
from app.core.types import AgentEvent
from app.memory import ContextManager, SQLiteMemoryStore
from app.observability import RetryPolicy
from app.providers.base import ToolCall
from app.security import PendingApproval, SecurityPolicy
from app.skills import SkillRegistry

logger = logging.getLogger(__name__)


def _translate_event(event: AgentEvent) -> Optional[tuple]:
    """Map an AgentLoop event onto the canonical shared session event schema."""
    data = event.data or {}
    step = event.step_number
    if event.event == "token":
        return "token", {"text": data.get("text", ""), "step": step}
    if event.event == "tool_call":
        return "tool_start", {
            "tool_call_id": data.get("tool_call_id") or data.get("id"),
            "name": data.get("name"),
            "arguments": data.get("arguments"),
            "step": step,
        }
    if event.event == "tool_result":
        return "tool_end", {
            "tool_call_id": data.get("tool_call_id") or data.get("id"),
            "name": data.get("name"),
            "output": data.get("output", ""),
            "is_error": bool(data.get("is_error")),
            "step": step,
        }
    # ``awaiting_approval`` is deliberately not translated: the turn runners
    # publish the canonical ``approval_required`` event (with run_id) right
    # after the agent returns, so mapping it here would duplicate the card.
    return None


def _pending_payload(pending: PendingApproval) -> Dict[str, Any]:
    return {
        "run_id": pending.run_id,
        "pending_tool_calls": _serialize_calls(pending.pending_tool_calls),
        "current_step": pending.current_step,
        "max_steps": pending.max_steps,
    }


def _serialize_calls(calls: List[ToolCall]) -> List[Dict[str, Any]]:
    return [
        call.model_dump() if hasattr(call, "model_dump") else dict(call)
        for call in calls
    ]


async def run_prompt_turn(turn: TurnState, request: Any) -> Optional[TurnOutcome]:
    """Execute one shared session prompt turn and publish canonical events."""
    facade = shared.facade()
    session_id = turn.session_id
    effective_prompt = request.prompt

    cmd_res = await CommandRegistry().dispatch(
        text=request.prompt,
        session_id=session_id,
        channel_name="web",
        model=request.model,
    )
    if cmd_res is not None:
        if cmd_res.handled:
            return TurnOutcome(
                "turn_complete",
                {
                    "answer": cmd_res.reply_text or "",
                    "stop_reason": cmd_res.stop_reason,
                    "total_steps": 0,
                    "model": request.model or "command",
                    "usage": {},
                },
            )
        if cmd_res.expanded_prompt:
            effective_prompt = cmd_res.expanded_prompt

    try:
        ledger, budget = shared._budget_gate()
    except HTTPException as exc:
        return TurnOutcome(
            "turn_error",
            {"detail": str(exc.detail), "status": exc.status_code},
        )

    memory_store = SQLiteMemoryStore()
    skill_registry = SkillRegistry()
    registry, mcp_manager = await shared._prepare_runtime_registry(
        memory_store=memory_store,
        session_id=session_id,
        skill_registry=skill_registry,
    )
    context_mgr = ContextManager(max_history_tokens=request.max_history_tokens)
    session_store = facade.SQLiteSessionStore()
    trace_store = facade.SQLiteTraceStore()
    effective_memory_context = await shared._build_memory_context(
        effective_prompt, request.memory_context, memory_store
    )
    skills_context = skill_registry.format_index_for_context(prompt=effective_prompt)
    trimmed_history = session_store.get_history(session_id)

    async def _on_event(ev: AgentEvent) -> None:
        translated = _translate_event(ev)
        if translated is not None:
            turn.emit(translated[0], translated[1])

    async def _on_subagent_event(label: str, ev: AgentEvent) -> None:
        translated = _translate_event(ev)
        if translated is not None:
            payload = dict(translated[1])
            payload["subagent"] = label
            turn.emit(translated[0], payload)

    try:
        async with facade.BedrockMantleProvider() as provider:
            provider.reasoning_effort = thinking_effort(
                resolve_thinking_level(session_id)
            )
            tool_schemas = shared._prepare_tool_schemas(
                registry,
                request,
                provider,
                trace_store,
                on_subagent_event=_on_subagent_event,
            )
            allowed_tool_names = shared._resolve_allowed_tools(
                registry, request.enabled_tools, request.disabled_tools
            )
            system_prompt = request.effective_system_prompt()
            agent = AgentLoop(
                provider=provider,
                system_prompt=system_prompt,
                workspace_context=request.workspace_context,
                memory_context=effective_memory_context,
                skills_context=skills_context,
                max_steps=request.max_steps,
                tools=tool_schemas,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=shared._build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=session_id,
                on_event=_on_event,
                run_id=turn.run_id,
                run_timeout_sec=request.run_timeout_sec,
                cancel_event=turn.cancel_event,
                budget_guard=budget,
            )
            effective_model = (
                turn.model
                if turn.model_supplied and turn.model
                else session_store.get_session_model(session_id)
            )
            try:
                result = await agent.run(
                    user_input=effective_prompt,
                    history=trimmed_history or None,
                    model=effective_model,
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return TurnOutcome("turn_error", {"detail": str(exc)})

            if result.stop_reason == "awaiting_approval":
                pending = PendingApproval(
                    run_id=turn.run_id,
                    session_id=session_id,
                    system_prompt=system_prompt,
                    workspace_context=request.workspace_context,
                    memory_context=effective_memory_context,
                    skills_context=skills_context,
                    model=result.model,
                    max_steps=request.max_steps,
                    current_step=result.total_steps,
                    history_offset=agent.context_history_count,
                    allowed_tools=allowed_tool_names,
                    enable_mesh=request.enable_mesh,
                    messages=result.messages,
                    pending_tool_calls=result.pending_tool_calls,
                    steps=result.steps,
                    run_timeout_sec=request.run_timeout_sec,
                    # Note: budget_guard is NOT persisted - recreated on resume
                )
                facade.SQLiteApprovalStore().save(pending)
                turn.emit("approval_required", _pending_payload(pending))
                return TurnOutcome(
                    "turn_complete",
                    {
                        "answer": result.answer,
                        "stop_reason": "awaiting_approval",
                        "total_steps": result.total_steps,
                        "model": result.model,
                        "trace_id": result.trace_id,
                        "usage": result.usage,
                        "approval": _pending_payload(pending),
                    },
                )

            if result.stop_reason == "cancelled":
                return TurnOutcome(
                    "turn_cancelled",
                    {
                        "answer": result.answer,
                        "stop_reason": "cancelled",
                        "total_steps": result.total_steps,
                        "model": result.model,
                        "trace_id": result.trace_id,
                        "usage": result.usage,
                    },
                )

            new_messages = result.messages[1 + agent.context_history_count :]
            session_store.append_messages(session_id, new_messages)
            await shared._extract_memories(
                provider,
                memory_store,
                effective_prompt,
                result.answer,
                session_id,
            )
            ledger.record(
                trace_id=result.trace_id,
                session_id=session_id,
                model=result.model,
                usage=result.usage,
                cost_usd=budget.cost_usd,
            )
            return TurnOutcome(
                "turn_complete",
                {
                    "answer": result.answer,
                    "stop_reason": result.stop_reason,
                    "total_steps": result.total_steps,
                    "model": result.model,
                    "trace_id": result.trace_id,
                    "usage": result.usage,
                },
            )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("Shared prompt turn failed")
        return TurnOutcome("turn_error", {"detail": str(exc)})
    finally:
        try:
            await mcp_manager.close_all()
        except Exception:  # pragma: no cover - cleanup must not mask result
            pass


async def run_approval_turn(
    turn: TurnState,
    approval_run_id: str,
    approved: bool,
    reason: Optional[str],
) -> Optional[TurnOutcome]:
    """Resume a paused approval inside the shared session coordinator."""
    facade = shared.facade()
    approval_store = facade.SQLiteApprovalStore()
    pending = approval_store.get(approval_run_id)
    if pending is None:
        return TurnOutcome(
            "turn_error",
            {"detail": f"Pending approval '{approval_run_id}' not found", "status": 404},
        )
    session_id = turn.session_id
    # ``approval_resolved`` is published once by the resolve route as a
    # pre_event, before this runner starts; do not emit it a second time.

    memory_store = SQLiteMemoryStore()
    skill_registry = SkillRegistry()
    registry, mcp_manager = await shared._prepare_runtime_registry(
        memory_store=memory_store,
        session_id=session_id,
        skill_registry=skill_registry,
    )
    context_mgr = ContextManager()
    trace_store = facade.SQLiteTraceStore()

    async def _on_event(ev: AgentEvent) -> None:
        translated = _translate_event(ev)
        if translated is not None:
            turn.emit(translated[0], translated[1])

    async def _on_subagent_event(label: str, ev: AgentEvent) -> None:
        translated = _translate_event(ev)
        if translated is not None:
            payload = dict(translated[1])
            payload["subagent"] = label
            turn.emit(translated[0], payload)

    # Build budget guard for resumed run (always fresh, not persisted)
    from app.observability.cost import build_run_budget, CostLedger
    ledger = CostLedger()
    budget_guard = build_run_budget()

    try:
        async with facade.BedrockMantleProvider() as provider:
            # Register all 3 mesh tools with shared blackboard when enable_mesh is true
            if pending.enable_mesh:
                shared._prepare_mesh_tools_with_blackboard(
                    registry=registry,
                    provider=provider,
                    trace_store=trace_store,
                    on_subagent_event=_on_subagent_event,
                )
            allowed_tool_names = (
                pending.allowed_tools
                if pending.allowed_tools is not None
                else registry.list_tools()
            )
            tool_schemas = registry.to_openai_tools(allowed_names=allowed_tool_names)
            agent = AgentLoop(
                provider=provider,
                system_prompt=pending.system_prompt,
                workspace_context=pending.workspace_context,
                memory_context=pending.memory_context,
                skills_context=pending.skills_context or "",
                max_steps=pending.max_steps,
                tools=tool_schemas or None,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=shared._build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=session_id,
                on_event=_on_event,
                run_id=turn.run_id,
                cancel_event=turn.cancel_event,
                run_timeout_sec=pending.run_timeout_sec,
                budget_guard=budget_guard,
            )
            try:
                result = await agent.resume(
                    messages=pending.messages,
                    pending_tool_calls=pending.pending_tool_calls,
                    steps=pending.steps,
                    current_step=pending.current_step,
                    approved=approved,
                    reason=reason,
                    model=pending.model,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return TurnOutcome("turn_error", {"detail": str(exc)})

            if result.stop_reason == "awaiting_approval":
                updated = PendingApproval(
                    run_id=turn.run_id,
                    session_id=session_id,
                    system_prompt=pending.system_prompt,
                    workspace_context=pending.workspace_context,
                    memory_context=pending.memory_context,
                    skills_context=pending.skills_context or "",
                    model=result.model,
                    max_steps=pending.max_steps,
                    current_step=result.total_steps,
                    history_offset=pending.history_offset,
                    allowed_tools=allowed_tool_names,
                    enable_mesh=pending.enable_mesh,
                    messages=result.messages,
                    pending_tool_calls=result.pending_tool_calls,
                    steps=result.steps,
                    run_timeout_sec=pending.run_timeout_sec,
                    # Note: budget_guard is NOT persisted - recreated on next resume
                )
                approval_store.delete(approval_run_id)
                approval_store.save(updated)
                turn.emit("approval_required", _pending_payload(updated))
                return TurnOutcome(
                    "turn_complete",
                    {
                        "answer": result.answer,
                        "stop_reason": "awaiting_approval",
                        "total_steps": result.total_steps,
                        "model": result.model,
                        "trace_id": result.trace_id,
                        "usage": result.usage,
                        "approval": _pending_payload(updated),
                    },
                )

            approval_store.delete(approval_run_id)
            if result.stop_reason == "cancelled":
                return TurnOutcome(
                    "turn_cancelled",
                    {
                        "answer": result.answer,
                        "stop_reason": "cancelled",
                        "total_steps": result.total_steps,
                        "model": result.model,
                        "trace_id": result.trace_id,
                        "usage": result.usage,
                    },
                )
            session_store = facade.SQLiteSessionStore()
            new_messages = result.messages[1 + pending.history_offset :]
            session_store.append_messages(session_id, new_messages)
            last_user = next(
                (
                    message.get("content", "")
                    if isinstance(message, dict)
                    else getattr(message, "content", "")
                    for message in reversed(pending.messages)
                    if (
                        message.get("role")
                        if isinstance(message, dict)
                        else getattr(message, "role", "")
                    )
                    == "user"
                ),
                "",
            )
            await shared._extract_memories(
                provider,
                memory_store,
                last_user,
                result.answer,
                session_id,
            )
            ledger.record(
                trace_id=result.trace_id,
                session_id=session_id,
                model=result.model,
                usage=result.usage,
                cost_usd=budget_guard.cost_usd if hasattr(budget_guard, 'cost_usd') else 0.0,
            )
            return TurnOutcome(
                "turn_complete",
                {
                    "answer": result.answer,
                    "stop_reason": result.stop_reason,
                    "total_steps": result.total_steps,
                    "model": result.model,
                    "trace_id": result.trace_id,
                    "usage": result.usage,
                },
            )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("Shared approval turn failed")
        return TurnOutcome("turn_error", {"detail": str(exc)})
    finally:
        try:
            await mcp_manager.close_all()
        except Exception:  # pragma: no cover
            pass

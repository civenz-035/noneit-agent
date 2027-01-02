"""Approval-resume turn runner and helpers for shared session turns."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from app.api.routes import agent_shared as shared
from app.api.routes.workspace_shared import resolve_session_workspace_context
from app.config import get_settings
from app.core.session_coordinator import TurnOutcome, TurnState
from app.core.types import AgentEvent
from app.core.work_modes import (
    ModePolicy,
    filter_tool_names,
    mode_from_approval_policy,
    normalize_mode,
)
from app.core.workers import is_read_only_worker
from app.memory import ContextManager, SQLiteMemoryStore
from app.observability import RetryPolicy
from app.security import PendingApproval
from app.skills import SkillRegistry
from app.workspace import get_shared_ssh_pool

logger = logging.getLogger(__name__)


def _shared_turn_module():
    from app.core import shared_turn

    return shared_turn


def _translate_event(event: AgentEvent) -> Optional[tuple]:
    return _shared_turn_module()._translate_event(event)


def _pending_payload(pending: PendingApproval) -> dict:
    return _shared_turn_module()._pending_payload(pending)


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
    session_store = facade.SQLiteSessionStore()
    try:
        workspace_backend, effective_workspace_context = (
            resolve_session_workspace_context(
                session_id,
                base_context=pending.workspace_context,
                session_store=session_store,
                pool=get_shared_ssh_pool(),
            )
        )
    except ValueError as exc:
        return TurnOutcome("turn_error", {"detail": str(exc), "status": 400})
    registry, mcp_manager = await shared._prepare_runtime_registry(
        memory_store=memory_store,
        session_id=session_id,
        skill_registry=skill_registry,
        workspace_backend=workspace_backend,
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
            risk_lookup = shared._build_risk_lookup(registry)
            allowed_tool_names = list(
                pending.allowed_tools
                if pending.allowed_tools is not None
                else registry.list_tools()
            )
            resumed_mode = normalize_mode(pending.work_mode) or mode_from_approval_policy(
                get_settings().approval_mode
            )
            resumed_worker = pending.worker or "general"
            policy_mode = (
                "guided"
                if resumed_mode == "brief" and pending.plan_approved
                else resumed_mode
            )
            scope_granted = pending.scope_granted or (approved and policy_mode == "guided")
            resumed_policy = ModePolicy(
                mode=resumed_mode,
                worker=resumed_worker,
                plan_approved=pending.plan_approved,
                scope_granted=scope_granted,
                worker_read_only=is_read_only_worker(resumed_worker),
            )
            allowed_tool_names = filter_tool_names(
                allowed_tool_names,
                risk_lookup,
                resumed_mode,
                resumed_worker,
                pending.plan_approved,
                is_read_only_worker(resumed_worker),
            )
            tool_schemas = registry.to_openai_tools(allowed_names=allowed_tool_names)
            agent = _shared_turn_module().AgentLoop(
                provider=provider,
                system_prompt=pending.system_prompt,
                workspace_context=effective_workspace_context,
                memory_context=pending.memory_context,
                skills_context=pending.skills_context or "",
                max_steps=pending.max_steps,
                tools=tool_schemas or None,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=resumed_policy,
                tool_risk_lookup=risk_lookup,
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=session_id,
                on_event=_on_event,
                run_id=turn.run_id,
                cancel_event=turn.cancel_event,
                run_timeout_sec=pending.run_timeout_sec,
                budget_guard=budget_guard,
                max_run_cost_usd=get_settings().max_run_cost_usd,
                cost_warn_ratio=0.8,
                run_guard_state=pending.run_guard_state,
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
                    work_mode=resumed_mode,
                    worker=resumed_worker,
                    plan_approved=pending.plan_approved,
                    scope_granted=resumed_policy.scope_granted,
                    run_guard_state=result.run_guard_state,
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
            last_user = next(
                (
                    _shared_turn_module()._message_text(message)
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
            new_messages = result.messages[1 + pending.history_offset :]
            new_messages = _shared_turn_module()._sanitize_new_messages(new_messages, last_user)
            session_store.append_messages(session_id, new_messages)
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

"""Detached turn runners for the shared multi-client session API."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.api.routes import agent_shared as shared
from app.api.routes.workspace_shared import resolve_session_workspace_context
from app.commands import CommandRegistry
from app.commands.settings import resolve_thinking_level, thinking_effort
from app.config import get_settings
from app.core.agent import AgentLoop
from app.core.attachments import AttachmentError, resolve_attachments
from app.core.session_coordinator import TurnOutcome, TurnState
from app.core.types import AgentEvent
from app.core.work_modes import (
    ModePolicy,
    filter_tool_names,
    mode_addendum,
    mode_from_approval_policy,
    normalize_mode,
)
from app.core.workers import (
    AUTO_WORKER,
    is_read_only_worker,
    normalize_worker,
    select_worker,
    worker_persona,
)
from app.memory import ContextManager, SQLiteMemoryStore
from app.observability import RetryPolicy
from app.providers.base import ToolCall
from app.security import PendingApproval, SecurityPolicy
from app.skills import SkillRegistry
from app.workspace import get_shared_ssh_pool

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


def _resolve_mode(session_store: Any, session_id: str, requested: Any) -> str:
    """Per-chat mode: explicit request > stored chat setting > legacy APPROVAL_MODE."""
    explicit = normalize_mode(requested if isinstance(requested, str) else None)
    if explicit:
        if session_store.get_session_setting(session_id, "mode") != explicit:
            session_store.set_session_setting(session_id, "mode", explicit)
        return explicit
    stored = normalize_mode(session_store.get_session_setting(session_id, "mode"))
    if stored:
        return stored
    return mode_from_approval_policy(get_settings().approval_mode)


def _compose_prompt(base: str, worker: str, mode: str, plan_approved: bool) -> str:
    parts = [base]
    persona = worker_persona(worker)
    if persona:
        parts.append(persona)
    addendum = mode_addendum(mode, plan_approved)
    if addendum:
        parts.append(addendum)
    return "\n\n".join(part for part in parts if part)


def _message_text(message: Any) -> str:
    """Text of a user message, collapsing multimodal content to its first text part."""
    raw = message.get("content", "") if isinstance(message, dict) else getattr(message, "content", "")
    if isinstance(raw, list):
        for part in raw:
            if isinstance(part, dict) and part.get("type") == "text":
                return str(part.get("text", ""))
        return ""
    return str(raw or "")


def _sanitize_new_messages(messages: List[Dict[str, Any]], history_text: str) -> List[Dict[str, Any]]:
    """Keep image data out of stored history: user list content becomes text + hashes."""
    cleaned = []
    for message in messages:
        if not isinstance(message, dict):
            cleaned.append(message)
            continue
        if message.get("role") == "user" and isinstance(message.get("content"), list):
            copy = dict(message)
            copy["content"] = history_text
            cleaned.append(copy)
        else:
            cleaned.append(message)
    return cleaned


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
    session_store = facade.SQLiteSessionStore()
    try:
        workspace_backend, effective_workspace_context = (
            resolve_session_workspace_context(
                session_id,
                base_context=getattr(request, "workspace_context", "") or "",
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
    context_mgr = ContextManager(max_history_tokens=request.max_history_tokens)
    trace_store = facade.SQLiteTraceStore()
    mode = _resolve_mode(session_store, session_id, getattr(request, "mode", None))
    plan_approved = bool(getattr(request, "plan_approved", False)) and mode == "brief"
    effective_memory_context = await shared._build_memory_context(
        effective_prompt, request.memory_context, memory_store
    )
    skills_context = skill_registry.format_index_for_context(prompt=effective_prompt)
    trimmed_history = session_store.get_history(session_id)
    effective_model = (
        turn.model
        if turn.model_supplied and turn.model
        else session_store.get_session_model(session_id)
    )
    try:
        attachment_info = resolve_attachments(
            session_id,
            getattr(request, "attachment_ids", None),
            effective_model,
        )
    except AttachmentError as exc:
        return TurnOutcome("turn_error", {"detail": str(exc), "status": 400})
    if attachment_info["model"] != (effective_model or ""):
        effective_model = attachment_info["model"] or effective_model
        turn.emit(
            "notice",
            {"message": f"Switched to vision model '{effective_model}' to read the image."},
        )
    history_text = effective_prompt
    if attachment_info["history_note"]:
        history_text = effective_prompt + "\n\n" + attachment_info["history_note"]
    if attachment_info["sha256s"]:
        turn.emit(
            "attachments",
            {
                "kinds": attachment_info["kinds"],
                "sha256": attachment_info["sha256s"],
                "count": len(attachment_info["sha256s"]),
            },
        )
    agent_text = history_text
    if attachment_info["text_context"]:
        agent_text = (
            effective_prompt
            + "\n\n[Device file attachments]\n"
            + attachment_info["text_context"]
            + ("\n\n" + attachment_info["history_note"] if attachment_info["history_note"] else "")
        )
    user_content = None
    if attachment_info["image_parts"]:
        user_content = [{"type": "text", "text": agent_text}] + attachment_info["image_parts"]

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
            requested_worker = getattr(request, "worker", None)
            if requested_worker and normalize_worker(requested_worker):
                session_store.set_session_setting(
                    session_id, "worker", normalize_worker(requested_worker)
                )
            else:
                requested_worker = (
                    session_store.get_session_setting(session_id, "worker")
                    or AUTO_WORKER
                )
            worker_choice = await select_worker(
                provider,
                effective_prompt,
                attachment_kinds=attachment_info["kinds"],
                requested=requested_worker,
                model=effective_model,
            )
            worker = worker_choice.worker
            worker_info = worker_choice.to_payload()
            worker_event = {
                "worker": worker,
                "mode": mode,
                "plan_approved": plan_approved,
                **worker_info,
            }
            risk_lookup = shared._build_risk_lookup(registry)
            worker_read_only = is_read_only_worker(worker)
            allowed_tool_names = shared._resolve_allowed_tools(
                registry, request.enabled_tools, request.disabled_tools
            )
            allowed_tool_names = filter_tool_names(
                allowed_tool_names,
                risk_lookup,
                mode,
                worker,
                plan_approved,
                worker_read_only,
            )
            allowed_set = set(allowed_tool_names)
            tool_schemas = [
                schema
                for schema in tool_schemas
                if (schema.get("function") or {}).get("name") in allowed_set
            ]
            policy = ModePolicy(
                mode=mode,
                worker=worker,
                plan_approved=plan_approved,
                worker_read_only=worker_read_only,
            )
            system_prompt = _compose_prompt(
                request.effective_system_prompt(), worker, mode, plan_approved
            )
            agent = AgentLoop(
                provider=provider,
                system_prompt=system_prompt,
                workspace_context=effective_workspace_context,
                memory_context=effective_memory_context,
                skills_context=skills_context,
                max_steps=request.max_steps,
                tools=tool_schemas or None,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=policy,
                tool_risk_lookup=risk_lookup,
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=session_id,
                on_event=_on_event,
                run_id=turn.run_id,
                run_timeout_sec=request.run_timeout_sec,
                cancel_event=turn.cancel_event,
                budget_guard=budget,
            )
            agent_text = user_content[0]["text"] if user_content else agent_text
            try:
                result = await agent.run(
                    user_input=agent_text,
                    user_content=user_content,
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
                    work_mode=mode,
                    worker=worker,
                    plan_approved=plan_approved,
                    scope_granted=policy.scope_granted,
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
            new_messages = _sanitize_new_messages(new_messages, history_text)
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
            final_stop_reason = result.stop_reason
            if mode == "brief" and not plan_approved and final_stop_reason not in (
                "awaiting_approval",
                "cancelled",
            ):
                final_stop_reason = "plan_ready"
            turn.emit("worker_selected", worker_event)
            return TurnOutcome(
                "turn_complete",
                {
                    "answer": result.answer,
                    "stop_reason": final_stop_reason,
                    "total_steps": result.total_steps,
                    "model": result.model,
                    "trace_id": result.trace_id,
                    "usage": result.usage,
                    "mode": mode,
                    "worker": worker,
                    "plan_ready": final_stop_reason == "plan_ready",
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
            agent = AgentLoop(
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
                    _message_text(message)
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
            new_messages = _sanitize_new_messages(new_messages, last_user)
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

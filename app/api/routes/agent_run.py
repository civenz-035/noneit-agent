"""Blocking and SSE-streaming agent run routes."""
import asyncio
from typing import Any, Dict, List
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.api.routes.agent_shared import (
    AgentRunRequest,
    AgentRunResponse,
    _budget_gate,
    _build_memory_context,
    _build_risk_lookup,
    _extract_memories,
    _prepare_runtime_registry,
    _prepare_tool_schemas,
    _resolve_allowed_tools,
    facade,
)
from app.commands import CommandRegistry
from app.commands.settings import resolve_thinking_level, thinking_effort
from app.core import AgentLoop, get_run_manager
from app.core.attachments import AttachmentError, resolve_attachments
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
from app.security import PendingApproval, Role, SecurityPolicy, require_auth
from app.skills import SkillRegistry
from app.api.routes.workspace_shared import (
    build_workspace_context_note,
    resolve_session_backend,
)
from app.workspace import get_shared_ssh_pool

router = APIRouter()


@router.post(
    "/agent/run",
    response_model=AgentRunResponse,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def run_agent(request: AgentRunRequest):
    """Run a bounded AgentLoop with tools, memory, and HITL security gate."""
    from app.core.session_coordinator import get_session_coordinator

    if request.session_id:
        active = get_session_coordinator().active_turn(request.session_id)
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Session '{request.session_id}' already has an active turn",
            )
    effective_prompt = request.prompt
    cmd_res = await CommandRegistry().dispatch(
        text=request.prompt,
        session_id=request.session_id or "web:default",
        channel_name="web",
        model=request.model,
    )
    if cmd_res is not None:
        if cmd_res.handled:
            return AgentRunResponse(
                answer=cmd_res.reply_text or "",
                stop_reason=cmd_res.stop_reason,
                total_steps=0,
                model=request.model or "command",
                session_id=request.session_id,
                steps=[],
            )
        if cmd_res.expanded_prompt:
            effective_prompt = cmd_res.expanded_prompt

    memory_store = SQLiteMemoryStore()
    skill_registry = SkillRegistry()
    session_store = facade().SQLiteSessionStore() if request.session_id else None
    try:
        workspace_backend, _ws_target, _ws_default = resolve_session_backend(
            session_id=request.session_id,
            session_store=session_store,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    effective_workspace_context = build_workspace_context_note(
        workspace_backend, request.workspace_context
    )
    registry, mcp_manager = await _prepare_runtime_registry(
        memory_store=memory_store,
        session_id=request.session_id,
        skill_registry=skill_registry,
        workspace_backend=workspace_backend,
    )
    context_mgr = ContextManager(max_history_tokens=request.max_history_tokens)
    trace_store = facade().SQLiteTraceStore()
    effective_memory_context = await _build_memory_context(
        effective_prompt, request.memory_context, memory_store
    )
    skills_context = skill_registry.format_index_for_context(prompt=effective_prompt)

    trimmed_history: List[Dict[str, Any]] = []
    if session_store and request.session_id:
        trimmed_history = session_store.get_history(request.session_id)

    run_id = uuid4().hex
    cancel_event = asyncio.Event()
    run_manager = get_run_manager()
    ledger, budget = _budget_gate()

    try:
        async with facade().BedrockMantleProvider() as provider:
            provider.reasoning_effort = thinking_effort(
                resolve_thinking_level(request.session_id)
            )
            tool_schemas = _prepare_tool_schemas(
                registry, request, provider, trace_store
            )
            allowed_tool_names = _resolve_allowed_tools(
                registry, request.enabled_tools, request.disabled_tools
            )
            agent = AgentLoop(
                provider=provider,
                system_prompt=request.effective_system_prompt(),
                workspace_context=effective_workspace_context,
                memory_context=effective_memory_context,
                skills_context=skills_context,
                max_steps=request.max_steps,
                tools=tool_schemas,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=_build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=request.session_id,
                run_id=run_id,
                run_timeout_sec=request.run_timeout_sec,
                cancel_event=cancel_event,
                budget_guard=budget,
            )
            effective_model = request.model or (
                session_store.get_session_model(request.session_id)
                if session_store and request.session_id
                else None
            )
            task = asyncio.create_task(
                agent.run(
                    user_input=effective_prompt,
                    history=trimmed_history or None,
                    model=effective_model,
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                )
            )
            run_manager.register(
                run_id=run_id,
                task=task,
                cancel_event=cancel_event,
                session_id=request.session_id,
            )
            try:
                result = await task
            finally:
                run_manager.unregister(run_id)
                await mcp_manager.close_all()

            if result.stop_reason == "awaiting_approval":
                approval_store = facade().SQLiteApprovalStore()
                approval_store.save(
                    PendingApproval(
                        run_id=run_id,
                        session_id=request.session_id,
                        system_prompt=request.effective_system_prompt(),
                        workspace_context=effective_workspace_context,
                        memory_context=effective_memory_context,
                        model=result.model,
                        max_steps=request.max_steps,
                        current_step=result.total_steps,
                        history_offset=agent.context_history_count,
                        allowed_tools=allowed_tool_names,
                        enable_mesh=request.enable_mesh,
                        messages=result.messages,
                        pending_tool_calls=result.pending_tool_calls,
                        steps=result.steps,
                        run_guard_state=result.run_guard_state,
                    )
                )
                return AgentRunResponse(
                    answer=result.answer,
                    stop_reason=result.stop_reason,
                    total_steps=result.total_steps,
                    model=result.model,
                    session_id=request.session_id,
                    run_id=run_id,
                    trace_id=result.trace_id,
                    usage=result.usage,
                    pending_tool_calls=result.pending_tool_calls,
                    steps=result.steps,
                )

            if session_store and request.session_id:
                new_messages = result.messages[1 + agent.context_history_count :]
                session_store.append_messages(request.session_id, new_messages)
            await _extract_memories(
                provider,
                memory_store,
                effective_prompt,
                result.answer,
                request.session_id,
            )
            ledger.record(
                trace_id=result.trace_id,
                session_id=request.session_id,
                model=result.model,
                usage=result.usage,
                cost_usd=budget.cost_usd,
            )

            return AgentRunResponse(
                answer=result.answer,
                stop_reason=result.stop_reason,
                total_steps=result.total_steps,
                model=result.model,
                session_id=request.session_id,
                run_id=run_id,
                trace_id=result.trace_id,
                usage=result.usage,
                steps=result.steps,
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post(
    "/agent/run/stream",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def run_agent_stream(request: AgentRunRequest):
    from app.core.session_coordinator import get_session_coordinator

    if request.session_id:
        active = get_session_coordinator().active_turn(request.session_id)
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Session '{request.session_id}' already has an active turn",
            )
    """Stream live AgentLoop events (SSE) for real-time monitoring."""
    effective_prompt = request.prompt
    cmd_res = await CommandRegistry().dispatch(
        text=request.prompt,
        session_id=request.session_id or "web:default",
        channel_name="web",
        model=request.model,
    )
    if cmd_res is not None:
        if cmd_res.handled:
            async def _cmd_stream():
                yield AgentEvent(
                    event="final_answer",
                    step_number=0,
                    data={
                        "answer": cmd_res.reply_text or "",
                        "stop_reason": cmd_res.stop_reason,
                        "total_steps": 0,
                        "model": request.model or "command",
                        "usage": {},
                    },
                ).to_sse()

            return StreamingResponse(
                _cmd_stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        if cmd_res.expanded_prompt:
            effective_prompt = cmd_res.expanded_prompt

    memory_store = SQLiteMemoryStore()
    skill_registry = SkillRegistry()
    session_store = facade().SQLiteSessionStore() if request.session_id else None
    try:
        workspace_backend, _ws_target, _ws_default = resolve_session_backend(
            session_id=request.session_id,
            session_store=session_store,
            pool=get_shared_ssh_pool(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    effective_workspace_context = build_workspace_context_note(
        workspace_backend, request.workspace_context
    )
    registry, mcp_manager = await _prepare_runtime_registry(
        memory_store=memory_store,
        session_id=request.session_id,
        skill_registry=skill_registry,
        workspace_backend=workspace_backend,
    )
    context_mgr = ContextManager(max_history_tokens=request.max_history_tokens)
    trace_store = facade().SQLiteTraceStore()
    effective_memory_context = await _build_memory_context(
        effective_prompt, request.memory_context, memory_store
    )
    skills_context = skill_registry.format_index_for_context(prompt=effective_prompt)

    trimmed_history: List[Dict[str, Any]] = []
    if session_store and request.session_id:
        trimmed_history = session_store.get_history(request.session_id)
    ledger, budget = _budget_gate()

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        run_id = uuid4().hex
        cancel_event = asyncio.Event()
        run_manager = get_run_manager()

        async def _on_event(ev: AgentEvent) -> None:
            await queue.put(ev)

        async def _on_subagent_event(label: str, ev: AgentEvent) -> None:
            await queue.put(
                AgentEvent(
                    event="subagent_event",
                    step_number=ev.step_number,
                    data={
                        "subagent": label,
                        "inner_event": ev.event,
                        "data": ev.data,
                    },
                )
            )

        async with facade().BedrockMantleProvider() as provider:
            provider.reasoning_effort = thinking_effort(
                resolve_thinking_level(request.session_id)
            )
            stream_tool_schemas = _prepare_tool_schemas(
                registry,
                request,
                provider,
                trace_store,
                on_subagent_event=_on_subagent_event,
            )
            allowed_tool_names = _resolve_allowed_tools(
                registry, request.enabled_tools, request.disabled_tools
            )
            agent = AgentLoop(
                provider=provider,
                system_prompt=request.effective_system_prompt(),
                workspace_context=effective_workspace_context,
                memory_context=effective_memory_context,
                skills_context=skills_context,
                max_steps=request.max_steps,
                tools=stream_tool_schemas,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=_build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=request.session_id,
                on_event=_on_event,
                run_id=run_id,
                run_timeout_sec=request.run_timeout_sec,
                cancel_event=cancel_event,
                budget_guard=budget,
            )

            effective_model = request.model or (
                session_store.get_session_model(request.session_id)
                if session_store and request.session_id
                else None
            )

            async def _runner():
                try:
                    return await agent.run(
                        user_input=effective_prompt,
                        history=trimmed_history or None,
                        model=effective_model,
                        temperature=request.temperature,
                        max_tokens=request.max_tokens,
                    )
                except Exception as exc:
                    await queue.put(
                        AgentEvent(
                            event="error", step_number=0, data={"detail": str(exc)}
                        )
                    )
                    return None
                finally:
                    run_manager.unregister(run_id)
                    await mcp_manager.close_all()
                    await queue.put(None)

            task = asyncio.create_task(_runner())
            run_manager.register(
                run_id=run_id,
                task=task,
                cancel_event=cancel_event,
                session_id=request.session_id,
            )
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item.to_sse()

            result = await task
            if result is not None:
                if result.stop_reason == "awaiting_approval":
                    facade().SQLiteApprovalStore().save(
                        PendingApproval(
                            run_id=run_id,
                            session_id=request.session_id,
                            system_prompt=request.effective_system_prompt(),
                            workspace_context=effective_workspace_context,
                            memory_context=effective_memory_context,
                            model=result.model,
                            max_steps=request.max_steps,
                            current_step=result.total_steps,
                            history_offset=agent.context_history_count,
                            allowed_tools=allowed_tool_names,
                            enable_mesh=request.enable_mesh,
                            messages=result.messages,
                            pending_tool_calls=result.pending_tool_calls,
                            steps=result.steps,
                            run_guard_state=result.run_guard_state,
                        )
                    )
                elif session_store and request.session_id:
                    new_messages = result.messages[1 + agent.context_history_count :]
                    session_store.append_messages(request.session_id, new_messages)
                await _extract_memories(
                    provider,
                    memory_store,
                    effective_prompt,
                    result.answer,
                    request.session_id,
                )
                ledger.record(
                    trace_id=result.trace_id,
                    session_id=request.session_id,
                    model=result.model,
                    usage=result.usage,
                    cost_usd=budget.cost_usd,
                )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/agent/runs/{run_id}/steer",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def steer_run(run_id: str, payload: Dict[str, str]):
    """Enqueue a mid-run steering instruction for the next step boundary."""
    from app.core.steer_queue import get_steer_queue

    text = payload.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Steering text cannot be empty.")

    run_manager = get_run_manager()
    active = run_manager.get(run_id)
    if active is None or active.task.done():
        raise HTTPException(
            status_code=404,
            detail=f"No active run with id '{run_id}'.",
        )

    steer_queue = get_steer_queue()
    queued = await steer_queue.enqueue(run_id, text)
    if not queued:
        raise HTTPException(
            status_code=409,
            detail="Steer queue is full. Wait and try again.",
        )

    return {"queued": True, "run_id": run_id}

"""HITL approvals and active run control routes."""
import asyncio
from typing import Any, Dict
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.api.routes.agent_shared import (
    AgentRunResponse,
    ApprovalDecisionRequest,
    _build_risk_lookup,
    _extract_memories,
    _prepare_mesh_tools_with_blackboard,
    _prepare_runtime_registry,
    facade,
)
from app.core import AgentLoop, get_run_manager
from app.core.types import AgentEvent
from app.memory import ContextManager, SQLiteMemoryStore
from app.observability import RetryPolicy
from app.security import PendingApproval, Role, SecurityPolicy, require_auth
from app.api.routes.workspace_shared import (
    build_workspace_context_note,
    resolve_session_backend,
)
from app.workspace import get_shared_ssh_pool

router = APIRouter()


@router.get("/agent/approvals", dependencies=[Depends(require_auth(Role.READER))])
async def list_pending_approvals() -> Dict[str, Any]:
    """List all paused agent runs awaiting human approval."""
    approval_store = facade().SQLiteApprovalStore()
    return {"approvals": approval_store.list_pending()}


@router.get("/agent/runs", dependencies=[Depends(require_auth(Role.READER))])
async def list_active_runs() -> Dict[str, Any]:
    """List currently active (in-flight) agent runs."""
    return {"runs": get_run_manager().list_active()}


@router.post(
    "/agent/runs/{run_id}/cancel",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def cancel_active_run(run_id: str) -> Dict[str, Any]:
    """Cancel an in-flight agent run by run_id."""
    cancelled = get_run_manager().cancel(run_id)
    if not cancelled:
        raise HTTPException(
            status_code=404, detail=f"Active run '{run_id}' not found"
        )
    return {"cancelled": True, "run_id": run_id}


@router.post(
    "/agent/approvals/{run_id}",
    response_model=AgentRunResponse,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def resolve_approval(run_id: str, decision: ApprovalDecisionRequest):
    """Approve or reject a paused agent run and resume execution."""
    approval_store = facade().SQLiteApprovalStore()
    pending = approval_store.get(run_id)
    if pending is None:
        raise HTTPException(
            status_code=404, detail=f"Pending approval '{run_id}' not found"
        )
    from app.core.session_coordinator import get_session_coordinator

    if pending.session_id:
        active = get_session_coordinator().active_turn(pending.session_id)
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Session '{pending.session_id}' has an active turn; "
                    "resolve this approval through /api/shared"
                ),
            )

    session_store = facade().SQLiteSessionStore() if pending.session_id else None
    workspace_backend, _ws_target, _ws_default = resolve_session_backend(
        session_id=pending.session_id,
        session_store=session_store,
        pool=get_shared_ssh_pool(),
    )
    effective_workspace_context = build_workspace_context_note(
        workspace_backend, pending.workspace_context
    )
    memory_store = SQLiteMemoryStore()
    registry, mcp_manager = await _prepare_runtime_registry(
        memory_store=memory_store,
        session_id=pending.session_id,
        workspace_backend=workspace_backend,
    )
    context_mgr = ContextManager()
    trace_store = facade().SQLiteTraceStore()

    # Build budget guard for resumed run (always fresh, not persisted)
    from app.observability.cost import build_run_budget, CostLedger
    ledger = CostLedger()
    budget_guard = build_run_budget()

    try:
        async with facade().BedrockMantleProvider() as provider:
            # Register all 3 mesh tools with shared blackboard when enable_mesh is true
            if pending.enable_mesh:
                _prepare_mesh_tools_with_blackboard(
                    registry=registry,
                    provider=provider,
                    trace_store=trace_store,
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
                workspace_context=effective_workspace_context,
                memory_context=pending.memory_context,
                skills_context=pending.skills_context or "",
                max_steps=pending.max_steps,
                tools=tool_schemas or None,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=_build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=pending.session_id,
                run_timeout_sec=pending.run_timeout_sec,
                budget_guard=budget_guard,
                run_guard_state=pending.run_guard_state,
            )
            result = await agent.resume(
                messages=pending.messages,
                pending_tool_calls=pending.pending_tool_calls,
                steps=pending.steps,
                current_step=pending.current_step,
                approved=decision.approved,
                reason=decision.reason,
                model=pending.model,
            )

            if result.stop_reason == "awaiting_approval":
                approval_store.save(
                    PendingApproval(
                        run_id=run_id,
                        session_id=pending.session_id,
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
                        budget_guard=budget_guard,
                        run_guard_state=result.run_guard_state,
                    )
                )
                return AgentRunResponse(
                    answer=result.answer,
                    stop_reason=result.stop_reason,
                    total_steps=result.total_steps,
                    model=result.model,
                    session_id=pending.session_id,
                    run_id=run_id,
                    trace_id=result.trace_id,
                    usage=result.usage,
                    pending_tool_calls=result.pending_tool_calls,
                    steps=result.steps,
                )

            approval_store.delete(run_id)
            if pending.session_id:
                session_store = facade().SQLiteSessionStore()
                new_messages = result.messages[1 + pending.history_offset :]
                session_store.append_messages(pending.session_id, new_messages)
            last_user = next(
                (
                    getattr(message, "content", "")
                    for message in reversed(pending.messages)
                    if getattr(message, "role", "") == "user"
                ),
                "",
            )
            await _extract_memories(
                provider,
                SQLiteMemoryStore(),
                last_user,
                result.answer,
                pending.session_id,
            )
            ledger.record(
                trace_id=result.trace_id,
                session_id=pending.session_id,
                model=result.model,
                usage=result.usage,
                cost_usd=budget_guard.cost_usd if hasattr(budget_guard, 'cost_usd') else 0.0,
            )

            return AgentRunResponse(
                answer=result.answer,
                stop_reason=result.stop_reason,
                total_steps=result.total_steps,
                model=result.model,
                session_id=pending.session_id,
                run_id=run_id,
                trace_id=result.trace_id,
                usage=result.usage,
                steps=result.steps,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        try:
            await mcp_manager.close_all()
        except Exception:
            pass


@router.post(
    "/agent/approvals/{run_id}/stream",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def resolve_approval_stream(run_id: str, decision: ApprovalDecisionRequest):
    """Approve or reject a paused agent run and stream live SSE events on resume."""
    approval_store = facade().SQLiteApprovalStore()
    pending = approval_store.get(run_id)
    if pending is None:
        raise HTTPException(
            status_code=404, detail=f"Pending approval '{run_id}' not found"
        )
    from app.core.session_coordinator import get_session_coordinator

    if pending.session_id:
        active = get_session_coordinator().active_turn(pending.session_id)
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Session '{pending.session_id}' has an active turn; "
                    "resolve this approval through /api/shared"
                ),
            )

    session_store = facade().SQLiteSessionStore() if pending.session_id else None
    workspace_backend, _ws_target, _ws_default = resolve_session_backend(
        session_id=pending.session_id,
        session_store=session_store,
        pool=get_shared_ssh_pool(),
    )
    effective_workspace_context = build_workspace_context_note(
        workspace_backend, pending.workspace_context
    )
    memory_store = SQLiteMemoryStore()
    registry, mcp_manager = await _prepare_runtime_registry(
        memory_store=memory_store,
        session_id=pending.session_id,
        workspace_backend=workspace_backend,
    )
    context_mgr = ContextManager()
    trace_store = facade().SQLiteTraceStore()

    # Build budget guard for resumed run (always fresh, not persisted)
    from app.observability.cost import build_run_budget, CostLedger
    ledger = CostLedger()
    budget_guard = build_run_budget()

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()

        async def _on_event(ev: AgentEvent) -> None:
            await queue.put(ev)

        async with facade().BedrockMantleProvider() as provider:
            # Register all 3 mesh tools with shared blackboard when enable_mesh is true
            if pending.enable_mesh:
                _prepare_mesh_tools_with_blackboard(
                    registry=registry,
                    provider=provider,
                    trace_store=trace_store,
                    on_subagent_event=_on_event,
                )
            allowed_tool_names = (
                pending.allowed_tools
                if pending.allowed_tools is not None
                else registry.list_tools()
            )
            tool_schemas = (
                registry.to_openai_tools(allowed_names=allowed_tool_names) or None
            )
            agent = AgentLoop(
                provider=provider,
                system_prompt=pending.system_prompt,
                workspace_context=effective_workspace_context,
                memory_context=pending.memory_context,
                skills_context=pending.skills_context or "",
                max_steps=pending.max_steps,
                tools=tool_schemas,
                tool_executor=lambda call: registry.execute(
                    call, allowed_names=allowed_tool_names
                ),
                context_manager=context_mgr,
                security_policy=SecurityPolicy.from_settings(),
                tool_risk_lookup=_build_risk_lookup(registry),
                retry_policy=RetryPolicy(),
                trace_store=trace_store,
                session_id=pending.session_id,
                on_event=_on_event,
                run_id=run_id,
                run_timeout_sec=pending.run_timeout_sec,
                budget_guard=budget_guard,
                run_guard_state=pending.run_guard_state,
            )

            async def _runner():
                try:
                    return await agent.resume(
                        messages=pending.messages,
                        pending_tool_calls=pending.pending_tool_calls,
                        steps=pending.steps,
                        current_step=pending.current_step,
                        approved=decision.approved,
                        reason=decision.reason,
                        model=pending.model,
                    )
                except Exception as exc:
                    await queue.put(
                        AgentEvent(
                            event="error", step_number=0, data={"detail": str(exc)}
                        )
                    )
                    return None
                finally:
                    await queue.put(None)

            task = asyncio.create_task(_runner())
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item.to_sse()

            result = await task
            if result is not None:
                if result.stop_reason == "awaiting_approval":
                    approval_store.save(
                        PendingApproval(
                            run_id=run_id,
                            session_id=pending.session_id,
                            system_prompt=pending.system_prompt,
                            workspace_context=pending.workspace_context,
                            memory_context=pending.memory_context,
                            skills_context=pending.skills_context or "",
                            model=result.model,
                            max_steps=pending.max_steps,
                            current_step=result.total_steps,
                            history_offset=pending.history_offset,
                            allowed_tools=pending.allowed_tools,
                            enable_mesh=pending.enable_mesh,
                            messages=result.messages,
                            pending_tool_calls=result.pending_tool_calls,
                            steps=result.steps,
                            run_timeout_sec=pending.run_timeout_sec,
                            budget_guard=budget_guard,
                            run_guard_state=result.run_guard_state,
                        )
                    )
                else:
                    approval_store.delete(run_id)
                    if pending.session_id:
                        new_messages = result.messages[1 + pending.history_offset :]
                        facade().SQLiteSessionStore().append_messages(
                            pending.session_id, new_messages
                        )
                    ledger.record(
                        trace_id=result.trace_id,
                        session_id=pending.session_id,
                        model=result.model,
                        usage=result.usage,
                        cost_usd=budget_guard.cost_usd if hasattr(budget_guard, 'cost_usd') else 0.0,
                    )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

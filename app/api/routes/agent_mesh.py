"""Multi-agent mesh workflow routes."""
import asyncio
from typing import Any, Dict
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.routes.agent_shared import MeshRunRequest, _prepare_runtime_registry, facade
from app.core.types import AgentEvent
from app.mesh import MeshBlackboard, MeshWorkflowRunner, create_default_mesh
from app.security import Role, require_auth

router = APIRouter()


@router.get("/agent/mesh", dependencies=[Depends(require_auth(Role.READER))])
async def list_mesh_specialists() -> Dict[str, Any]:
    """List available specialist subagent profiles in the default mesh."""
    mesh = create_default_mesh()
    return {
        "specialists": [p.model_dump() for p in mesh.list_profiles()],
    }


@router.post("/agent/mesh/run", dependencies=[Depends(require_auth(Role.ADMIN))])
async def run_mesh_workflow(request: MeshRunRequest) -> Dict[str, Any]:
    """Execute multiple specialist subagents in parallel with shared blackboard state."""
    registry, mcp_manager = await _prepare_runtime_registry()
    trace_store = facade().SQLiteTraceStore()
    blackboard = MeshBlackboard(initial_state=request.initial_state)
    try:
        async with facade().BedrockMantleProvider() as provider:
            runner = MeshWorkflowRunner(
                provider=provider,
                tool_registry=registry,
                mesh_registry=create_default_mesh(),
                blackboard=blackboard,
                trace_store=trace_store,
            )
            outcomes = await runner.run_parallel(
                request.tasks, concurrency=request.concurrency
            )
        return {
            "outcomes": [o.model_dump() for o in outcomes],
            "shared_state": blackboard.snapshot(),
        }
    finally:
        await mcp_manager.close_all()


@router.post("/agent/mesh/stream", dependencies=[Depends(require_auth(Role.ADMIN))])
async def stream_mesh_workflow(request: MeshRunRequest):
    """Stream live subagent_event SSE frames from parallel mesh specialists."""
    registry, mcp_manager = await _prepare_runtime_registry()
    trace_store = facade().SQLiteTraceStore()
    blackboard = MeshBlackboard(initial_state=request.initial_state)

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()

        async def _on_subagent(label: str, ev: AgentEvent) -> None:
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

        async def _runner() -> None:
            try:
                async with facade().BedrockMantleProvider() as provider:
                    runner = MeshWorkflowRunner(
                        provider=provider,
                        tool_registry=registry,
                        mesh_registry=create_default_mesh(),
                        blackboard=blackboard,
                        trace_store=trace_store,
                    )
                    outcomes = await runner.run_parallel(
                        request.tasks,
                        concurrency=request.concurrency,
                        on_subagent_event=_on_subagent,
                    )
                await queue.put(
                    AgentEvent(
                        event="mesh_complete",
                        step_number=0,
                        data={
                            "outcomes": [o.model_dump() for o in outcomes],
                            "shared_state": blackboard.snapshot(),
                        },
                    )
                )
            except Exception as exc:
                await queue.put(
                    AgentEvent(event="error", step_number=0, data={"detail": str(exc)})
                )
            finally:
                await mcp_manager.close_all()
                await queue.put(None)

        task = asyncio.create_task(_runner())
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item.to_sse()
        await task

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

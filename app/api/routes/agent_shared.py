"""Shared schemas, dependency helpers, and runtime setup for agent routes."""
import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.core import DEFAULT_SYSTEM_PROMPT
from app.core.run_guards import DEFAULT_MAX_STEPS, MAX_STEPS_LIMIT
from app.core.voice_persona import apply_voice_persona
from app.core.types import AgentStep
from app.memory import MemoryType, SQLiteMemoryStore
from app.memory.extraction import MemoryExtractor
from app.memory.hybrid import HybridMemorySearch
from app.observability import SQLiteTraceStore
from app.observability.cost import CostLedger, build_run_budget, check_day_budget
from app.mesh import (
    DelegateParallelTool,
    DelegateTaskTool,
    MeshBlackboard,
    SharedStateTool,
    SubagentTaskSpec,
    create_default_mesh,
)
from app.providers.base import ToolCall
from app.security import RiskLevel
from app.skills import SkillRegistry
from app.tools import MCPClientManager, PluginLoader, ToolRegistry, create_default_registry
from app.workspace import WorkspaceBackend

logger = logging.getLogger(__name__)

_HYBRID_SEARCHERS: Dict[str, HybridMemorySearch] = {}


def facade():
    """Return the agent route facade so monkeypatches on app.api.routes.agent apply."""
    from app.api.routes import agent

    return agent


def _hybrid_for(store: SQLiteMemoryStore) -> HybridMemorySearch:
    """Reuse one searcher (and its backfill flag) per memory database."""
    key = str(store.db_path)
    searcher = _HYBRID_SEARCHERS.get(key)
    if searcher is None:
        searcher = HybridMemorySearch(store)
        _HYBRID_SEARCHERS[key] = searcher
    return searcher


async def _recall(
    prompt: str,
    store: SQLiteMemoryStore,
    limit: int,
    memory_type: Optional[MemoryType] = None,
) -> List[Any]:
    """Hybrid recall with a keyword-only fallback if embeddings are unavailable."""
    try:
        return await _hybrid_for(store).search(prompt, limit=limit, memory_type=memory_type)
    except Exception as exc:  # pragma: no cover - defensive fallback
        logger.warning("hybrid memory search failed, using FTS only: %s", exc)
        return store.search(prompt, limit=limit, memory_type=memory_type)


def _budget_gate() -> Tuple[CostLedger, Any]:
    """Refuse a run when today's caps are spent; otherwise start a run budget."""
    ledger = CostLedger()
    decision = check_day_budget(ledger)
    if not decision.allowed:
        raise HTTPException(status_code=429, detail=decision.reason)
    return ledger, build_run_budget()


async def _extract_memories(
    provider: Any,
    store: SQLiteMemoryStore,
    prompt: str,
    answer: str,
    session_id: Optional[str],
) -> None:
    """Run post-turn auto-memory extraction; never fail the user's run."""
    if not get_settings().auto_memory_enabled or not session_id or not answer.strip():
        return
    try:
        extractor = MemoryExtractor(provider=provider, store=store)
        saved = await asyncio.wait_for(
            extractor.extract(prompt, answer, session_id=session_id), timeout=20.0
        )
        if saved:
            logger.info("auto-memory saved %d item(s) for session %s", len(saved), session_id)
    except Exception as exc:
        logger.warning("auto-memory extraction skipped: %s", exc)


class AgentRunRequest(BaseModel):
    prompt: str
    session_id: Optional[str] = None
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    voice_mode: bool = Field(
        default=False, description="Append the spoken-delivery persona layer to the prompt"
    )
    workspace_context: str = ""
    memory_context: str = ""
    model: Optional[str] = None
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=MAX_STEPS_LIMIT)
    max_history_tokens: int = Field(default=6000, ge=256, le=100000)
    temperature: float = 0.7
    max_tokens: int = 4096
    enabled_tools: Optional[List[str]] = None
    disabled_tools: Optional[List[str]] = None
    enable_mesh: bool = False
    run_timeout_sec: Optional[float] = Field(default=None, ge=1.0, le=600.0)
    mode: Optional[str] = None
    worker: Optional[str] = None
    attachment_ids: List[str] = Field(default_factory=list)
    plan_approved: bool = False

    def effective_system_prompt(self) -> str:
        """The prompt handed to AgentLoop, with the voice layer when requested."""
        if not self.voice_mode:
            return self.system_prompt
        return apply_voice_persona(self.system_prompt)


class AgentRunResponse(BaseModel):
    answer: str
    stop_reason: str
    total_steps: int
    model: str
    session_id: Optional[str] = None
    run_id: Optional[str] = None
    trace_id: Optional[str] = None
    usage: Dict[str, int] = Field(default_factory=dict)
    pending_tool_calls: List[ToolCall] = Field(default_factory=list)
    steps: List[AgentStep]


class ApprovalDecisionRequest(BaseModel):
    approved: bool
    reason: Optional[str] = None


class MeshRunRequest(BaseModel):
    tasks: List[SubagentTaskSpec] = Field(..., min_length=1)
    concurrency: int = Field(default=4, ge=1, le=8)
    initial_state: Dict[str, Any] = Field(default_factory=dict)


class MemoryCreateRequest(BaseModel):
    content: str = Field(..., min_length=1)
    memory_type: MemoryType = "fact"
    tags: Optional[List[str]] = None
    source_session_id: Optional[str] = None
    importance: int = Field(default=5, ge=1, le=10)


async def _build_memory_context(
    prompt: str,
    explicit_memory: str,
    memory_store: SQLiteMemoryStore,
    limit: int = 5,
    max_chars: int = 2000,
) -> str:
    """Combine caller-supplied memory_context with hybrid auto-recalled memories."""
    recalled = await _recall(prompt, memory_store, limit) if prompt.strip() else []
    recalled_text = SQLiteMemoryStore.format_for_context(recalled, max_chars=max_chars)
    parts = [part for part in (explicit_memory.strip(), recalled_text.strip()) if part]
    return "\n\n".join(parts)


def _build_risk_lookup(registry: ToolRegistry):
    def lookup(tool_name: str) -> RiskLevel:
        tool = registry.get(tool_name)
        return tool.risk_level if tool is not None else RiskLevel.READ_ONLY

    return lookup


def _resolve_allowed_tools(
    registry: ToolRegistry,
    requested: Optional[List[str]] = None,
    disabled: Optional[List[str]] = None,
) -> List[str]:
    available = registry.list_tools()
    available_set = set(available)
    blocked = set(disabled or [])
    unknown_disabled = sorted(blocked - available_set)
    if unknown_disabled:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown disabled_tools: {', '.join(unknown_disabled)}",
        )
    if requested is not None:
        unknown_requested = sorted(set(requested) - available_set)
        if unknown_requested:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown enabled_tools: {', '.join(unknown_requested)}",
            )
    # Filtering is deny-list only: a legacy saved enabled_tools allow-list
    # must not strip tools registered after it was saved.
    return [name for name in available if name not in blocked]


def _prepare_tool_schemas(
    registry: ToolRegistry,
    request: AgentRunRequest,
    provider: Any,
    trace_store: SQLiteTraceStore,
    on_subagent_event: Optional[Any] = None,
) -> Optional[List[Dict[str, Any]]]:
    if request.enable_mesh:
        mesh_registry = create_default_mesh()
        blackboard = MeshBlackboard()
        registry.register(
            DelegateTaskTool(
                provider=provider,
                tool_registry=registry,
                mesh_registry=mesh_registry,
                trace_store=trace_store,
                blackboard=blackboard,
                on_subagent_event=on_subagent_event,
            )
        )
        registry.register(
            DelegateParallelTool(
                provider=provider,
                tool_registry=registry,
                mesh_registry=mesh_registry,
                trace_store=trace_store,
                blackboard=blackboard,
                on_subagent_event=on_subagent_event,
            )
        )
        registry.register(SharedStateTool(blackboard=blackboard, author="coordinator"))
    allowed = _resolve_allowed_tools(
        registry, request.enabled_tools, request.disabled_tools
    )
    return registry.to_openai_tools(allowed_names=allowed) or None


def _prepare_mesh_tools_with_blackboard(
    registry: ToolRegistry,
    provider: Any,
    trace_store: SQLiteTraceStore,
    on_subagent_event: Optional[Any] = None,
) -> MeshBlackboard:
    """Register all 3 mesh tools with a shared blackboard for approval-resume paths."""
    mesh_registry = create_default_mesh()
    blackboard = MeshBlackboard()
    registry.register(
        DelegateTaskTool(
            provider=provider,
            tool_registry=registry,
            mesh_registry=mesh_registry,
            trace_store=trace_store,
            blackboard=blackboard,
            on_subagent_event=on_subagent_event,
        )
    )
    registry.register(
        DelegateParallelTool(
            provider=provider,
            tool_registry=registry,
            mesh_registry=mesh_registry,
            trace_store=trace_store,
            blackboard=blackboard,
            on_subagent_event=on_subagent_event,
        )
    )
    registry.register(SharedStateTool(blackboard=blackboard, author="coordinator"))
    return blackboard


async def _prepare_runtime_registry(
    memory_store: Optional[Any] = None,
    session_id: Optional[str] = None,
    skill_registry: Optional[SkillRegistry] = None,
    workspace_backend: Optional[WorkspaceBackend] = None,
) -> tuple:
    """Create a ToolRegistry with builtins, local plugins, and enabled MCP tools."""
    registry = create_default_registry(
        memory_store=memory_store,
        session_id=session_id,
        skill_registry=skill_registry,
        workspace_backend=workspace_backend,
    )
    PluginLoader().load_into(registry)
    mcp_manager = MCPClientManager()
    await mcp_manager.connect_and_register(registry)
    return registry, mcp_manager

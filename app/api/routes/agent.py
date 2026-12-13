"""Agent routes facade — aggregates domain sub-routers and re-exports monkeypatchable deps."""
from fastapi import APIRouter

from app.api.routes import (
    agent_approvals,
    agent_mesh,
    agent_run,
    agent_sessions,
    agent_tools,
)
from app.core.prompt_files import get_prompt_files
from app.memory import SQLiteSessionStore
from app.observability import SQLiteTraceStore
from app.providers.bedrock_mantle import BedrockMantleProvider
from app.security import SQLiteApprovalStore

__all__ = [
    "BedrockMantleProvider",
    "SQLiteApprovalStore",
    "SQLiteSessionStore",
    "SQLiteTraceStore",
    "get_prompt_files",
    "router",
]

router = APIRouter()
router.include_router(agent_tools.router)
router.include_router(agent_sessions.router)
router.include_router(agent_mesh.router)
router.include_router(agent_approvals.router)
router.include_router(agent_run.router)

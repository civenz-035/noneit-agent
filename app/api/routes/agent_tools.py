"""Tools, models, prompts, skills, plugins, MCP, and auth status routes."""
from typing import Any, Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.routes.agent_shared import _prepare_runtime_registry, facade
from app.config import AppSettings
from app.security import Role, require_auth
from app.skills import SkillRegistry
from app.tools import (
    MCPClient,
    MCPConfigStore,
    MCPServerConfig,
    PluginLoader,
    create_default_registry,
)

router = APIRouter()


@router.get("/auth/status")
async def auth_status() -> Dict[str, Any]:
    """Report whether API token authentication is enabled."""
    cfg = AppSettings.from_env()
    return {
        "auth_required": bool(cfg.api_auth_token or cfg.api_readonly_token),
    }


@router.get("/agent/tools", dependencies=[Depends(require_auth(Role.READER))])
async def list_agent_tools() -> Dict[str, Any]:
    """List available builtin, plugin, and MCP tools with OpenAI schemas."""
    registry, mcp_manager = await _prepare_runtime_registry()
    try:
        return {
            "tools": registry.list_tools(),
            "tool_info": registry.list_tool_info(),
            "schemas": registry.to_openai_tools(),
            "mcp_errors": mcp_manager.errors,
        }
    finally:
        await mcp_manager.close_all()


@router.get("/agent/models", dependencies=[Depends(require_auth(Role.READER))])
async def list_agent_models() -> Dict[str, Any]:
    """List available LLM models from the provider, with safe fallback."""
    async with facade().BedrockMantleProvider(timeout=5.0) as provider:
        default_model = provider.default_model
        try:
            models = await provider.list_models()
            models.sort(key=lambda m: (m["id"] != default_model, m["id"]))
            return {
                "default_model": default_model,
                "source": "proxy",
                "models": models,
            }
        except Exception as exc:
            return {
                "default_model": default_model,
                "source": "fallback",
                "error": str(exc),
                "models": [
                    {
                        "id": default_model,
                        "owned_by": "system",
                        "status": "fallback",
                        "region": "default",
                    }
                ],
            }


class PromptFileUpdate(BaseModel):
    file: str = Field(..., description="SOUL.md or AGENTS.md")
    content: str = Field(..., description="Full markdown content for the file")


@router.get("/agent/prompt", dependencies=[Depends(require_auth(Role.READER))])
async def read_agent_prompt() -> Dict[str, Any]:
    """Return the operator-editable prompt files and their status."""
    files = facade().get_prompt_files()
    files.ensure_defaults()
    return {
        **files.status(),
        "content": files.read_templates(),
    }


@router.put("/agent/prompt", dependencies=[Depends(require_auth(Role.ADMIN))])
async def update_agent_prompt(payload: PromptFileUpdate) -> Dict[str, Any]:
    """Save one prompt file so the next run picks it up without a restart."""
    files = facade().get_prompt_files()
    try:
        saved = files.write(payload.file, payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"saved": saved, **files.status()}


@router.get("/skills", dependencies=[Depends(require_auth(Role.READER))])
async def list_skills() -> Dict[str, Any]:
    """List discovered skills (progressive disclosure metadata only)."""
    registry = SkillRegistry()
    skills = registry.list_skills()
    return {
        "skills": [s.model_dump() for s in skills],
        "count": len(skills),
    }


@router.get("/skills/{name}", dependencies=[Depends(require_auth(Role.READER))])
async def get_skill(name: str) -> Dict[str, Any]:
    """Retrieve the full SKILL.md document for a specific skill."""
    registry = SkillRegistry()
    skill = registry.get_skill(name)
    if skill is None:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    return {"skill": skill.model_dump()}


@router.get("/tools/plugins", dependencies=[Depends(require_auth(Role.READER))])
async def list_tool_plugins() -> Dict[str, Any]:
    """List discovered Python tool plugins and any load errors."""
    registry = create_default_registry()
    report = PluginLoader().load_into(registry)
    return report.model_dump()


@router.get("/mcp/servers", dependencies=[Depends(require_auth(Role.READER))])
async def list_mcp_servers() -> Dict[str, Any]:
    """List configured MCP servers."""
    servers = MCPConfigStore().list_servers()
    return {"servers": [s.model_dump() for s in servers], "count": len(servers)}


@router.post("/mcp/servers", dependencies=[Depends(require_auth(Role.ADMIN))])
async def upsert_mcp_server(config: MCPServerConfig) -> Dict[str, Any]:
    """Register or update an MCP server configuration."""
    saved = MCPConfigStore().upsert_server(config)
    return {"server": saved.model_dump()}


@router.delete("/mcp/servers/{name}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def delete_mcp_server(name: str) -> Dict[str, Any]:
    """Remove an MCP server configuration by name."""
    deleted = MCPConfigStore().delete_server(name)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    return {"deleted": True, "name": name}


@router.post(
    "/mcp/servers/{name}/discover",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def discover_mcp_server_tools(name: str) -> Dict[str, Any]:
    """Connect to a configured MCP server and list its exposed tools."""
    config = MCPConfigStore().get_server(name)
    if config is None:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    try:
        async with MCPClient(config) as client:
            tools = await client.list_tools()
        return {
            "server": name,
            "tools": [t.model_dump() for t in tools],
            "count": len(tools),
        }
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to discover tools from MCP server '{name}': {exc}",
        ) from exc

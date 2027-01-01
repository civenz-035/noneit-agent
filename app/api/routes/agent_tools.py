"""Tools, models, prompts, skills, plugins, and MCP routes."""
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.routes.agent_shared import _prepare_runtime_registry, facade
from app.config import get_settings
from app.api.routes import skills as skills_routes
from app.security import Role, require_auth
from app.tools import (
    MCPClient,
    MCPConfigStore,
    MCPServerConfig,
)
from app.tools.plugin_installer import (
    PLUGIN_TEMPLATES,
    PluginInstallError,
    delete_plugin,
    install_plugin,
    list_plugins_detailed,
    render_template,
)

router = APIRouter()
router.include_router(skills_routes.router)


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
    default_model = ""
    try:
        provider = facade().BedrockMantleProvider(timeout=5.0)
        default_model = provider.default_model
        async with provider as entered:
            default_model = entered.default_model or default_model
            models = await provider.list_models()
            models.sort(key=lambda m: (m["id"] != default_model, m["id"]))
            return {
                "default_model": default_model,
                "source": "proxy",
                "models": models,
            }
    except Exception as exc:
        default_model = default_model or get_settings().model_name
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


class PluginInstallRequest(BaseModel):
    name: str = Field(..., description="Plugin identifier (a-z, 0-9, -, _)")
    code: Optional[str] = Field(default=None, description="Raw Python plugin source code")
    template: str = Field(default="echo", description="Starter template if code is omitted")
    description: str = Field(default="", description="Tool description for generated template")
    overwrite: bool = Field(default=False, description="Allow replacing an existing plugin")
    validate_load: bool = Field(default=True, description="Test-load plugin before keeping it")


@router.get("/tools/plugins", dependencies=[Depends(require_auth(Role.READER))])
async def list_tool_plugins() -> Dict[str, Any]:
    """List discovered Python tool plugins with metadata and any load errors."""
    return list_plugins_detailed()


@router.get("/tools/plugins/template", dependencies=[Depends(require_auth(Role.READER))])
async def get_plugin_template(
    name: str = "my-tool",
    template: str = "echo",
    description: str = "",
) -> Dict[str, Any]:
    """Return rendered starter Python code for a new plugin."""
    try:
        code = render_template(name, template=template, description=description)
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "template": template,
        "templates": sorted(PLUGIN_TEMPLATES.keys()),
        "code": code,
    }


@router.post("/tools/plugins/install", dependencies=[Depends(require_auth(Role.ADMIN))])
async def install_tool_plugin(payload: PluginInstallRequest) -> Dict[str, Any]:
    """Install a Python tool plugin from code or template and verify it loads."""
    try:
        return install_plugin(
            name=payload.name,
            code=payload.code,
            template=payload.template,
            description=payload.description,
            overwrite=payload.overwrite,
            validate=payload.validate_load,
        )
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/tools/plugins/{name}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def remove_tool_plugin(name: str) -> Dict[str, Any]:
    """Remove an installed Python tool plugin by name."""
    try:
        deleted = delete_plugin(name)
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Plugin '{name}' not found")
    return {"deleted": True, "name": name}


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

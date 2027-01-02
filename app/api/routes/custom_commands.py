"""HTTP routes for custom slash commands and unified import."""
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.commands.custom_commands import (
    delete_custom_command,
    execute_import,
    list_custom_commands,
    preview_import,
    upsert_custom_command,
)
from app.security import Role, require_auth

router = APIRouter()


class CustomCommandPayload(BaseModel):
    name: str = Field(..., description="Unique command slug")
    description: str = Field(default="", description="Short description")
    prompt_template: str = Field(..., description="Prompt template with $ARGUMENTS")
    aliases: Optional[list[str]] = Field(default=None, description="Optional aliases")


class ImportPayload(BaseModel):
    filename: str = Field(..., description="Original filename")
    content: str = Field(..., description="Raw file content")
    force_type: Optional[str] = Field(
        default=None, description="Force 'skill' or 'command'; auto-detect if omitted"
    )


@router.get("/commands/custom", dependencies=[Depends(require_auth(Role.READER))])
async def get_custom_commands() -> Dict[str, Any]:
    """List all custom slash commands."""
    items = list_custom_commands()
    return {"commands": items, "count": len(items)}


@router.post("/commands/custom", dependencies=[Depends(require_auth(Role.ADMIN))])
async def create_custom_command(payload: CustomCommandPayload) -> Dict[str, Any]:
    """Create or update a custom slash command."""
    try:
        result = upsert_custom_command(
            name=payload.name,
            description=payload.description,
            prompt_template=payload.prompt_template,
            aliases=payload.aliases,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"saved": True, "command": result}


@router.delete(
    "/commands/custom/{name}", dependencies=[Depends(require_auth(Role.ADMIN))]
)
async def remove_custom_command(name: str) -> Dict[str, Any]:
    """Delete a custom slash command by name."""
    try:
        result = delete_custom_command(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, **result}


@router.post(
    "/skills-commands/import",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def import_skill_or_command(payload: ImportPayload) -> Dict[str, Any]:
    """Auto-detect and import a Skill or Custom Command.

    - If the file looks like a SKILL.md (has keywords/triggers), imports as Skill.
    - Otherwise imports as Custom Command.
    - Returns the created record with `import_type` field.
    """
    try:
        result = execute_import(
            filename=payload.filename,
            content=payload.content,
            force_type=payload.force_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"imported": True, **result}


@router.post(
    "/skills-commands/import/preview",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def preview_skill_or_command_import(
    payload: ImportPayload,
) -> Dict[str, Any]:
    """Preview what an import would create without committing."""
    preview = preview_import(filename=payload.filename, content=payload.content)
    return preview.model_dump()

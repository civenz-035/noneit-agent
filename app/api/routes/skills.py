"""Interactive Skills Manager API: CRUD, import, toggle, and validation."""
from typing import Any, Dict, List, Optional, Union
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.security import Role, require_auth
from app.skills import store as skill_store

router = APIRouter()


class SkillUpsert(BaseModel):
    """Create/update payload from form fields or imported raw SKILL.md."""

    name: Optional[str] = None
    description: Optional[str] = None
    keywords: Optional[Union[List[str], str]] = None
    instructions: Optional[str] = None
    raw_markdown: Optional[str] = None
    source: Optional[str] = None
    enabled: Optional[bool] = None


class SkillToggle(BaseModel):
    enabled: bool = Field(...)


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/skills", dependencies=[Depends(require_auth(Role.READER))])
async def list_skills() -> Dict[str, Any]:
    items = skill_store.list_skill_details()
    return {"skills": items, "count": len(items)}


@router.get("/skills/{skill_id:path}", dependencies=[Depends(require_auth(Role.READER))])
async def get_skill(skill_id: str) -> Dict[str, Any]:
    try:
        detail = skill_store.get_skill_detail(skill_id)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return {"skill": detail, **detail}


@router.put("/skills/{skill_id:path}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def put_skill(skill_id: str, payload: SkillUpsert) -> Dict[str, Any]:
    try:
        detail = skill_store.upsert_skill(skill_id, payload.model_dump())
    except ValueError as exc:
        raise _bad_request(exc) from exc
    return {"saved": True, "skill": detail, **detail}


@router.patch(
    "/skills/{skill_id:path}/toggle", dependencies=[Depends(require_auth(Role.ADMIN))]
)
async def patch_skill_toggle(skill_id: str, payload: SkillToggle) -> Dict[str, Any]:
    try:
        detail = skill_store.toggle_skill(skill_id, payload.enabled)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return {"skill": detail, **detail}


@router.delete("/skills/{skill_id:path}", dependencies=[Depends(require_auth(Role.ADMIN))])
async def delete_skill(skill_id: str) -> Dict[str, Any]:
    try:
        result = skill_store.delete_skill(skill_id)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return {"ok": True, **result}

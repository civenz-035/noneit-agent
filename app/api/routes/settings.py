"""Runtime settings routes - voice chat preferences."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.security import Role, require_auth
from app.settings_store import (
    VOICE_GENDERS,
    clear_override,
    load_overrides,
    set_override,
)

router = APIRouter()


class VoiceSettingsUpdate(BaseModel):
    """Patch for the voice preferences; omitted fields stay untouched."""

    enabled: Optional[bool] = None
    gender: Optional[str] = None
    reset: bool = False


def _voice_state() -> Dict[str, Any]:
    cfg = get_settings()
    overrides = load_overrides()
    return {
        "enabled": cfg.voice_enabled,
        "gender": cfg.voice_gender,
        "genders": list(VOICE_GENDERS),
        "sources": {
            "enabled": "override" if "VOICE_ENABLED" in overrides else "env",
            "gender": "override" if "VOICE_GENDER" in overrides else "env",
        },
    }


@router.get("/settings/voice")
async def read_voice_settings(
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    return _voice_state()


@router.post("/settings/voice")
async def update_voice_settings(
    payload: VoiceSettingsUpdate,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    if payload.reset:
        clear_override("VOICE_ENABLED")
        clear_override("VOICE_GENDER")
    if payload.gender is not None:
        gender = payload.gender.strip().lower()
        if gender not in VOICE_GENDERS:
            raise HTTPException(
                status_code=400,
                detail=f"gender must be one of {', '.join(VOICE_GENDERS)}",
            )
        set_override("VOICE_GENDER", gender)
    if payload.enabled is not None:
        set_override("VOICE_ENABLED", "true" if payload.enabled else "false")
    get_settings.cache_clear()
    return _voice_state()

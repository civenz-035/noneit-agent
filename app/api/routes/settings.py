"""Runtime settings routes - voice chat preferences."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.security import Role, require_auth
from app.voice.tts import format_tts_pct, parse_tts_scale
from app.settings_store import (
    APPROVAL_MODES,
    VOICE_ENGINES,
    VOICE_GENDERS,
    VOICE_STT_PROVIDERS,
    VOICE_WHATSAPP_REPLIES,
    clear_override,
    load_overrides,
    set_override,
)

router = APIRouter()


class VoiceSettingsUpdate(BaseModel):
    """Patch for the voice preferences; omitted fields stay untouched."""

    enabled: Optional[bool] = None
    gender: Optional[str] = None
    engine: Optional[str] = None
    stt_provider: Optional[str] = None
    whatsapp_reply: Optional[str] = None
    rate: Optional[float] = None
    pitch: Optional[float] = None
    reset: bool = False


_CHOICES = {
    "gender": ("VOICE_GENDER", VOICE_GENDERS),
    "engine": ("VOICE_WEB_ENGINE", VOICE_ENGINES),
    "stt_provider": ("VOICE_STT_PROVIDER", VOICE_STT_PROVIDERS),
    "whatsapp_reply": ("VOICE_WHATSAPP_REPLY", VOICE_WHATSAPP_REPLIES),
}


def _voice_state() -> Dict[str, Any]:
    cfg = get_settings()
    overrides = load_overrides()
    return {
        "enabled": cfg.voice_enabled,
        "gender": cfg.voice_gender,
        "engine": cfg.voice_web_engine,
        "stt_provider": cfg.voice_stt_provider,
        "whatsapp_reply": cfg.voice_whatsapp_reply,
        "rate": parse_tts_scale(cfg.voice_tts_rate, 0.6, 1.6),
        "pitch": parse_tts_scale(cfg.voice_tts_pitch, 0.65, 1.35),
        "genders": list(VOICE_GENDERS),
        "engines": list(VOICE_ENGINES),
        "stt_providers": list(VOICE_STT_PROVIDERS),
        "whatsapp_replies": list(VOICE_WHATSAPP_REPLIES),
        "sources": {
            "enabled": "override" if "VOICE_ENABLED" in overrides else "env",
            "gender": "override" if "VOICE_GENDER" in overrides else "env",
            "engine": "override" if "VOICE_WEB_ENGINE" in overrides else "env",
            "stt_provider": "override" if "VOICE_STT_PROVIDER" in overrides else "env",
            "whatsapp_reply": (
                "override" if "VOICE_WHATSAPP_REPLY" in overrides else "env"
            ),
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
        for env_name in ("VOICE_ENABLED", "VOICE_TTS_RATE", "VOICE_TTS_PITCH") + tuple(
            env for env, _choices in _CHOICES.values()
        ):
            clear_override(env_name)
    for field, (env_name, choices) in _CHOICES.items():
        value = getattr(payload, field)
        if value is None:
            continue
        normalised = value.strip().lower()
        if normalised not in choices:
            raise HTTPException(
                status_code=400,
                detail=f"{field} must be one of {', '.join(choices)}",
            )
        set_override(env_name, normalised)
    if payload.enabled is not None:
        set_override("VOICE_ENABLED", "true" if payload.enabled else "false")
    if payload.rate is not None:
        if not 0.6 <= payload.rate <= 1.6:
            raise HTTPException(status_code=400, detail="rate must be between 0.6 and 1.6")
        set_override("VOICE_TTS_RATE", format_tts_pct(payload.rate, 0.6, 1.6))
    if payload.pitch is not None:
        if not 0.65 <= payload.pitch <= 1.35:
            raise HTTPException(status_code=400, detail="pitch must be between 0.65 and 1.35")
        set_override("VOICE_TTS_PITCH", format_tts_pct(payload.pitch, 0.65, 1.35))
    get_settings.cache_clear()
    return _voice_state()


class ApprovalSettingsUpdate(BaseModel):
    """Patch for the tool approval mode."""

    mode: Optional[str] = None
    reset: bool = False


def _approval_state() -> Dict[str, Any]:
    cfg = get_settings()
    overrides = load_overrides()
    return {
        "mode": cfg.approval_mode,
        "modes": list(APPROVAL_MODES),
        "source": "override" if "APPROVAL_MODE" in overrides else "env",
    }


@router.get("/settings/approval")
async def read_approval_settings(
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    return _approval_state()


@router.post("/settings/approval")
async def update_approval_settings(
    payload: ApprovalSettingsUpdate,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    if payload.reset:
        clear_override("APPROVAL_MODE")
    if payload.mode is not None:
        normalized = payload.mode.strip().lower()
        if normalized not in APPROVAL_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"mode must be one of {', '.join(APPROVAL_MODES)}",
            )
        set_override("APPROVAL_MODE", normalized)
    get_settings.cache_clear()
    return _approval_state()

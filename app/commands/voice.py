"""Slash command handler for /voice (web voice chat preferences)."""
from app.config import get_settings
from app.settings_store import (
    VOICE_GENDERS,
    clear_override,
    load_overrides,
    set_override,
)

_ON = {"on", "enable", "enabled", "true", "1", "เปิด"}
_OFF = {"off", "disable", "disabled", "false", "0", "ปิด"}


def _state_line() -> str:
    cfg = get_settings()
    state = "เปิด" if cfg.voice_enabled else "ปิด"
    return (
        f"Voice: `{state}` · เสียง: `{cfg.voice_gender}`\n"
        "ตั้งค่า: `/voice on|off`, `/voice female|male`, `/voice reset`\n"
        "ในเว็บ กดปุ่ม 🎤 ที่ช่องพิมพ์เพื่อพูด แล้ว agent จะตอบด้วยเสียง"
    )


def handle_voice_command(args: str) -> str:
    """Show or change the voice chat settings."""
    raw = args.strip().lower()
    if not raw or raw in {"status", "show"}:
        return _state_line()

    if raw == "reset":
        clear_override("VOICE_ENABLED")
        clear_override("VOICE_GENDER")
        get_settings.cache_clear()
        return "รีเซ็ตค่าเสียงกลับไปใช้ environment แล้ว\n" + _state_line()

    if raw in _ON or raw in _OFF:
        set_override("VOICE_ENABLED", "true" if raw in _ON else "false")
        get_settings.cache_clear()
        return _state_line()

    if raw in VOICE_GENDERS:
        set_override("VOICE_GENDER", raw)
        get_settings.cache_clear()
        return _state_line()

    return (
        f"ไม่รู้จัก `{args.strip()}`\n"
        "ใช้ `/voice on|off`, `/voice female|male` หรือ `/voice reset`"
    )


def voice_overrides() -> dict:
    """Current persisted voice overrides (for debugging / display)."""
    overrides = load_overrides()
    return {k: v for k, v in overrides.items() if k.startswith("VOICE_")}

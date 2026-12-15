"""Slash command handler for /voice (web voice chat preferences)."""
from app.config import get_settings
from app.settings_store import (
    VOICE_ENGINES,
    VOICE_GENDERS,
    VOICE_STT_PROVIDERS,
    VOICE_WHATSAPP_REPLIES,
    clear_override,
    load_overrides,
    set_override,
)

_ON = {"on", "enable", "enabled", "true", "1", "เปิด"}
_OFF = {"off", "disable", "disabled", "false", "0", "ปิด"}
_OVERRIDABLE = (
    "VOICE_ENABLED",
    "VOICE_GENDER",
    "VOICE_WEB_ENGINE",
    "VOICE_STT_PROVIDER",
    "VOICE_WHATSAPP_REPLY",
)


def _state_line() -> str:
    cfg = get_settings()
    state = "เปิด" if cfg.voice_enabled else "ปิด"
    transcribe = "ตั้งไว้" if cfg.voice_transcribe_bucket else "ยังไม่ตั้ง"
    return (
        f"Voice: `{state}` · เสียง: `{cfg.voice_gender}` · "
        f"เอนจินเว็บ: `{cfg.voice_web_engine}`\n"
        f"ถอดเสียง: `{cfg.voice_stt_provider}` · "
        f"ตอบกลับ WhatsApp: `{cfg.voice_whatsapp_reply}` · "
        f"bucket Transcribe: `{transcribe}`\n"
        "ตั้งค่า: `/voice on|off`, `/voice female|male`, "
        "`/voice browser|server`, `/voice transcribe|whisper`, "
        "`/voice text|voice`, `/voice reset`\n"
        "ในเว็บ กดปุ่ม 🎤 ที่ช่องพิมพ์เพื่อพูด แล้ว agent จะตอบด้วยเสียง"
    )


def handle_voice_command(args: str) -> str:
    """Show or change the voice chat settings."""
    raw = args.strip().lower()
    if not raw or raw in {"status", "show"}:
        return _state_line()

    if raw == "reset":
        for env_name in _OVERRIDABLE:
            clear_override(env_name)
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

    if raw in VOICE_ENGINES:
        set_override("VOICE_WEB_ENGINE", raw)
        get_settings.cache_clear()
        return _state_line()

    if raw in VOICE_STT_PROVIDERS:
        set_override("VOICE_STT_PROVIDER", raw)
        get_settings.cache_clear()
        return _state_line()

    if raw in VOICE_WHATSAPP_REPLIES:
        set_override("VOICE_WHATSAPP_REPLY", raw)
        get_settings.cache_clear()
        return _state_line()

    return (
        f"ไม่รู้จัก `{args.strip()}`\n"
        "ใช้ `/voice on|off`, `/voice female|male`, `/voice browser|server`, "
        "`/voice transcribe|whisper`, `/voice text|voice` หรือ `/voice reset`"
    )


def voice_overrides() -> dict:
    """Current persisted voice overrides (for debugging / display)."""
    overrides = load_overrides()
    return {k: v for k, v in overrides.items() if k.startswith("VOICE_")}

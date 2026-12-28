"""Runtime settings overlay persisted to ``data/settings.json``.

Slash commands (``/settings``, ``/set``) read and write this overlay; values
are applied on top of the environment in :func:`app.config.get_settings` via
``dataclasses.replace``, so parsing stays identical to the env path. Secrets
written here never leave the box (file is 0600 and ``data/`` is git-ignored).
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from app.config import AppSettings
from app.core.work_modes import WORK_MODES
from app.core.workers import AUTO_WORKER, WORKERS

AGENT_WORKER_CHOICES = (AUTO_WORKER,) + tuple(WORKERS.keys())

THINKING_LEVELS = ("off", "low", "medium", "high")
APPROVAL_MODES = ("ask", "auto_write", "autopilot")
VOICE_GENDERS = ("female", "male")
VOICE_STT_PROVIDERS = ("transcribe", "whisper")
VOICE_ENGINES = ("browser", "server")
VOICE_WHATSAPP_REPLIES = ("text", "voice", "both")
VOICE_TTS_PROVIDERS = ("edge",)


class SettingSpec:
    """Metadata for one configurable setting."""

    __slots__ = ("env", "attr", "kind", "group", "help", "choices", "secret", "restart")

    def __init__(
        self,
        env: str,
        attr: str,
        kind: str,
        group: str,
        help: str,
        choices: tuple = (),
        secret: bool = False,
        restart: bool = False,
    ) -> None:
        self.env = env
        self.attr = attr
        self.kind = kind  # text|int|float|bool|choice|path|secret
        self.group = group
        self.help = help
        self.choices = choices
        self.secret = secret
        self.restart = restart


CATALOG: List[SettingSpec] = [
    SettingSpec("ENABLE_TERMINAL", "enable_terminal", "bool", "เวิร์กสเปซ", "เปิดแท็บเทอร์มินัลแบบ interactive ในเว็บ"),
    SettingSpec("DEFAULT_WORK_MODE", "default_mode", "choice", "เอเจนต์", "โหมดงานเริ่มต้นของแชทใหม่: plan/brief/guided/auto", choices=WORK_MODES),
    SettingSpec("DEFAULT_WORKER", "default_worker", "choice", "เอเจนต์", "ผู้เชี่ยวชาญเริ่มต้นของแชทใหม่ (auto = เลือกอัตโนมัติ)", choices=AGENT_WORKER_CHOICES),
    SettingSpec("WORKER_ROUTER_MODEL", "worker_router_model", "text", "เอเจนต์", "โมเดลสำหรับ router เลือก worker อัตโนมัติ (ว่าง = ใช้โมเดลหลัก)"),
    SettingSpec("MODEL_BASE_URL", "model_base_url", "text", "โมเดล", "OpenAI-compatible base URL"),
    SettingSpec("MODEL_API_KEY", "model_api_key", "secret", "โมเดล", "API key (ว่างได้กับ proxy ภายใน)", secret=True),
    SettingSpec("MODEL_NAME", "model_name", "text", "โมเดล", "ชื่อโมเดลเริ่มต้น"),
    SettingSpec("MODEL_TIMEOUT_SEC", "model_timeout_sec", "float", "โมเดล", "timeout ต่อ request (วินาที)"),
    SettingSpec("THINKING_MODE", "thinking_mode", "choice", "โมเดล", "thinking mode: off/low/medium/high (ส่งเป็น reasoning_effort)", choices=THINKING_LEVELS),
    SettingSpec("VOICE_ENABLED", "voice_enabled", "bool", "เสียง", "เปิดปุ่มไมค์และเสียงพูดตอบในเว็บ"),
    SettingSpec("VOICE_GENDER", "voice_gender", "choice", "เสียง", "เสียงพูดตอบ: female/male (ขึ้นกับเสียงที่มีในเครื่อง)", choices=VOICE_GENDERS),
    SettingSpec("VOICE_STT_PROVIDER", "voice_stt_provider", "choice", "เสียง", "ถอดเสียงข้อความเสียง: transcribe (AWS) หรือ whisper (HTTP)", choices=VOICE_STT_PROVIDERS),
    SettingSpec("VOICE_STT_LANGUAGE", "voice_stt_language", "text", "เสียง", "ภาษาของการถอดเสียง (th)"),
    SettingSpec("VOICE_STT_URL", "voice_stt_url", "text", "เสียง", "endpoint /v1/audio/transcriptions สำหรับ provider whisper"),
    SettingSpec("VOICE_STT_API_KEY", "voice_stt_api_key", "secret", "เสียง", "API key ของ endpoint whisper", secret=True),
    SettingSpec("VOICE_STT_MODEL", "voice_stt_model", "text", "เสียง", "ชื่อโมเดลที่ส่งให้ endpoint whisper"),
    SettingSpec("VOICE_AWS_REGION", "voice_aws_region", "text", "เสียง", "region ของ Amazon Transcribe"),
    SettingSpec("VOICE_TRANSCRIBE_BUCKET", "voice_transcribe_bucket", "text", "เสียง", "S3 bucket ชั่วคราวสำหรับ Amazon Transcribe"),
    SettingSpec("VOICE_TTS_PROVIDER", "voice_tts_provider", "choice", "เสียง", "ผู้ให้บริการเสียงพูดจากเซิร์ฟเวอร์", choices=VOICE_TTS_PROVIDERS),
    SettingSpec("VOICE_TTS_VOICE", "voice_tts_voice", "text", "เสียง", "override ชื่อเสียง edge-tts (ว่าง = ตาม gender)"),
    SettingSpec("VOICE_TTS_RATE", "voice_tts_rate", "text", "เสียง", "ความเร็วเสียงพูด เช่น +0% หรือ -10%"),
    SettingSpec("VOICE_TTS_PITCH", "voice_tts_pitch", "text", "เสียง", "โทนเสียงพูด (ทุ้ม-แหลม) เช่น +0% หรือ -20%"),
    SettingSpec("VOICE_WEB_ENGINE", "voice_web_engine", "choice", "เสียง", "เสียงพูดในเว็บ: browser (เครื่องผู้ใช้) หรือ server (/api/voice/tts)", choices=VOICE_ENGINES),
    SettingSpec("VOICE_WHATSAPP_REPLY", "voice_whatsapp_reply", "choice", "เสียง", "ตอบข้อความเสียงใน WhatsApp เป็น text, voice หรือ both", choices=VOICE_WHATSAPP_REPLIES),
    SettingSpec("WEB_SEARCH_PROVIDER", "web_search_provider", "choice", "เว็บ", "duckduckgo หรือ brave", choices=("duckduckgo", "brave")),
    SettingSpec("BRAVE_SEARCH_API_KEY", "brave_search_api_key", "secret", "เว็บ", "Brave Search API key", secret=True),
    SettingSpec("WEB_SEARCH_URL", "web_search_url", "text", "เว็บ", "DuckDuckGo HTML endpoint"),
    SettingSpec("WEB_FETCH_MAX_CHARS", "web_fetch_max_chars", "int", "เว็บ", "ตัวอักษรสูงสุดต่อหน้าที่ fetch"),
    SettingSpec("WEB_TIMEOUT_SEC", "web_timeout_sec", "float", "เว็บ", "timeout ของ web tools (วินาที)"),
    SettingSpec("EMBEDDINGS_MODEL", "embeddings_model", "text", "ความจำ", "โมเดล embeddings (ว่าง = ปิด semantic)"),
    SettingSpec("EMBEDDINGS_BASE_URL", "embeddings_base_url", "text", "ความจำ", "base URL ของ embeddings"),
    SettingSpec("EMBEDDINGS_TIMEOUT_SEC", "embeddings_timeout_sec", "float", "ความจำ", "timeout ของ embeddings (วินาที)"),
    SettingSpec("AUTO_MEMORY_ENABLED", "auto_memory_enabled", "bool", "ความจำ", "ดึงความจำอัตโนมัติหลังแชท"),
    SettingSpec("MODEL_PRICES_JSON", "model_prices_json", "text", "งบประมาณ", "ราคา token ต่อโมเดล (JSON)"),
    SettingSpec("MAX_RUN_TOKENS", "max_run_tokens", "int", "งบประมาณ", "token สูงสุดต่อ run (0 = ไม่จำกัด)"),
    SettingSpec("MAX_DAY_TOKENS", "max_day_tokens", "int", "งบประมาณ", "token สูงสุดต่อวัน (0 = ไม่จำกัด)"),
    SettingSpec("MAX_RUN_COST_USD", "max_run_cost_usd", "float", "งบประมาณ", "ค่าใช้จ่ายสูงสุดต่อ run USD (0 = ไม่จำกัด)"),
    SettingSpec("MAX_DAY_COST_USD", "max_day_cost_usd", "float", "งบประมาณ", "ค่าใช้จ่ายสูงสุดต่อวัน USD (0 = ไม่จำกัด)"),
    SettingSpec("SCHEDULER_UTC_OFFSET_HOURS", "scheduler_utc_offset_hours", "int", "ตัวจับเวลา", "timezone offset ของ cron"),
    SettingSpec("SCHEDULER_POLL_SEC", "scheduler_poll_sec", "int", "ตัวจับเวลา", "ช่วงเวลา poll (วินาที)"),
    SettingSpec("PAR_API_TOKEN", "api_auth_token", "secret", "ความปลอดภัย", "admin token (ว่าง = open mode)", secret=True),
    SettingSpec("PAR_READONLY_TOKEN", "api_readonly_token", "secret", "ความปลอดภัย", "read-only token", secret=True),
    SettingSpec("APPROVAL_MODE", "approval_mode", "choice", "ความปลอดภัย", "โหมดอนุมัติคำสั่ง: ask (ถามทุกครั้ง) | auto_write (เขียนไฟล์อัตโนมัติ) | autopilot (รันอัตโนมัติทั้งหมด)", choices=APPROVAL_MODES),
    SettingSpec("BAILEYS_GATEWAY_URL", "baileys_gateway_url", "text", "ช่องทาง", "Baileys gateway URL"),
    SettingSpec("BAILEYS_GATEWAY_TOKEN", "baileys_gateway_token", "secret", "ช่องทาง", "Baileys gateway token", secret=True),
    SettingSpec("WHATSAPP_ACCESS_TOKEN", "whatsapp_access_token", "secret", "ช่องทาง", "Cloud API access token", secret=True),
    SettingSpec("WHATSAPP_PHONE_NUMBER_ID", "whatsapp_phone_number_id", "text", "ช่องทาง", "Cloud API phone number id"),
    SettingSpec("WHATSAPP_VERIFY_TOKEN", "whatsapp_verify_token", "secret", "ช่องทาง", "Cloud API verify token", secret=True),
    SettingSpec("WHATSAPP_APP_SECRET", "whatsapp_app_secret", "secret", "ช่องทาง", "Cloud API app secret", secret=True),
    SettingSpec("WHATSAPP_API_VERSION", "whatsapp_api_version", "text", "ช่องทาง", "Graph API version"),
    SettingSpec("WHATSAPP_ALLOWED_SENDERS", "whatsapp_allowed_senders", "text", "ช่องทาง", "JID ที่อนุญาต (คั่นด้วย ,)"),
    SettingSpec("WORKSPACE_ROOT", "workspace_root", "path", "พาธ", "รากของ workspace (เปลี่ยนได้จาก UI ผ่าน /api/agent/workspace/root)"),
    SettingSpec("SESSIONS_DB_PATH", "sessions_db_path", "path", "พาธ", "ฐานข้อมูล sessions", restart=True),
    SettingSpec("MEMORY_DB_PATH", "memory_db_path", "path", "พาธ", "ฐานข้อมูล memory", restart=True),
    SettingSpec("APPROVALS_DB_PATH", "approvals_db_path", "path", "พาธ", "ฐานข้อมูล approvals", restart=True),
    SettingSpec("TRACES_DB_PATH", "traces_db_path", "path", "พาธ", "ฐานข้อมูล traces", restart=True),
    SettingSpec("PROMPTS_DIR", "prompts_dir", "path", "พาธ", "โฟลเดอร์ persona prompts", restart=True),
    SettingSpec("SCHEDULER_ENABLED", "scheduler_enabled", "bool", "ตัวจับเวลา", "เปิด scheduler (ต้องรีสตาร์ท)", restart=True),
    SettingSpec("APP_HOST", "app_host", "text", "แอป", "bind address (ต้องรีสตาร์ท)", restart=True),
    SettingSpec("APP_PORT", "app_port", "int", "แอป", "พอร์ต (ต้องรีสตาร์ท)", restart=True),
]

_CATALOG_BY_ENV: Dict[str, SettingSpec] = {spec.env: spec for spec in CATALOG}


def _store_path() -> Path:
    return Path(os.getenv("SETTINGS_STORE_PATH", "data/settings.json")).resolve()


def load_overrides() -> Dict[str, str]:
    """Read persisted overrides as ``{ENV_NAME: raw_value}``."""
    path = _store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k).upper(): str(v) for k, v in data.items() if isinstance(v, str)}


def save_overrides(overrides: Mapping[str, str]) -> None:
    """Persist overrides atomically with 0600 permissions."""
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(dict(overrides), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def set_override(env_name: str, raw: str) -> None:
    overrides = load_overrides()
    overrides[env_name.upper()] = raw
    save_overrides(overrides)


def clear_override(env_name: str) -> bool:
    overrides = load_overrides()
    if env_name.upper() not in overrides:
        return False
    del overrides[env_name.upper()]
    save_overrides(overrides)
    return True


def parse_value(spec: SettingSpec, raw: str) -> Any:
    """Parse a raw string into the Python value the field expects."""
    kind = spec.kind
    text = raw.strip()
    if kind == "secret" or kind == "text" or kind == "path":
        if kind == "path":
            return Path(os.path.expandvars(os.path.expanduser(text))).resolve()
        return text
    if kind == "int":
        return int(text)
    if kind == "float":
        return float(text)
    if kind == "bool":
        low = text.lower()
        if low in {"1", "true", "yes", "on"}:
            return True
        if low in {"0", "false", "no", "off"}:
            return False
        raise ValueError("ต้องเป็น true/false")
    if kind == "choice":
        low = text.lower()
        if low not in spec.choices:
            raise ValueError(f"ต้องเป็นหนึ่งใน {', '.join(spec.choices)}")
        return low
    raise ValueError(f"ชนิดไม่รองรับ: {kind}")


def apply_overrides(cfg: AppSettings, overrides: Optional[Mapping[str, str]] = None) -> AppSettings:
    """Layer persisted overrides on top of an env-derived snapshot."""
    over = load_overrides() if overrides is None else dict(overrides)
    if not over:
        return cfg
    changes: Dict[str, Any] = {}
    for env_name, raw in over.items():
        spec = _CATALOG_BY_ENV.get(env_name)
        if spec is None or spec.restart:
            continue  # unknown or boot-only key: ignore rather than half-apply
        try:
            changes[spec.attr] = parse_value(spec, raw)
        except (TypeError, ValueError):
            continue  # a corrupt override must never block startup
    if not changes:
        return cfg
    return replace(cfg, **changes)


def describe_settings(cfg: AppSettings, overrides: Mapping[str, str]) -> List[Dict[str, Any]]:
    """Serialize the catalog with current value + source for display."""
    rows: List[Dict[str, Any]] = []
    for spec in CATALOG:
        current = getattr(cfg, spec.attr)
        source = "override" if spec.env in overrides else "env"
        if spec.secret:
            shown = "(ตั้งไว้)" if current else "(ยังไม่ตั้ง)"
        elif isinstance(current, bool):
            shown = "true" if current else "false"
        else:
            shown = str(current)
        rows.append(
            {
                "key": spec.env,
                "group": spec.group,
                "value": shown,
                "source": source,
                "settable": not spec.restart,
                "restart": spec.restart,
                "help": spec.help,
                "secret": spec.secret,
            }
        )
    return rows

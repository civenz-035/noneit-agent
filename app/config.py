"""Central application settings sourced from environment variables."""
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Optional

_ENV_VAR_RE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def _effective_home() -> str:
    """Home directory even when the service environment did not export HOME."""
    home = (os.getenv("HOME") or os.getenv("USERPROFILE") or "").strip()
    if home:
        return home
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        try:
            return str(Path.home())
        except RuntimeError:
            return ""


def expand_path_vars(value: str, *, strict: bool = False, name: str = "path") -> str:
    """Expand ``$NAME``/``${NAME}`` and ``~`` without requiring HOME to be exported."""
    home = _effective_home()

    def _replace(match: "re.Match[str]") -> str:
        key = match.group(1) or match.group(2)
        if key == "HOME":
            return home or match.group(0)
        if key == "USERPROFILE":
            return os.getenv("USERPROFILE") or home or match.group(0)
        return os.getenv(key, match.group(0))

    expanded = _ENV_VAR_RE.sub(_replace, value or "")
    if expanded == "~" or expanded.startswith("~/") or expanded.startswith("~\\"):
        if home:
            expanded = home + expanded[1:]
        else:
            expanded = os.path.expanduser(expanded)
    if strict and "$" in expanded:
        raise ValueError(
            f"{name} contains an unresolved environment variable: {expanded!r}"
        )
    return expanded


def _env_path(name: str, default: str) -> Path:
    """Resolve a path from env, expanding `$HOME`/`~` (systemd does not)."""
    raw = expand_path_vars(os.getenv(name, default), strict=True, name=name)
    return Path(raw).resolve()


def _optional_env_path(name: str, default: str) -> Path:
    raw = expand_path_vars(os.getenv(name, default), strict=False, name=name)
    return Path(os.path.expanduser(raw))


def _as_bool(raw: Optional[str], default: bool) -> bool:
    """Parse common truthy/falsey env values without raising on typos."""
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class AppSettings:
    app_name: str
    app_env: str
    app_host: str
    app_port: int
    model_base_url: str
    model_api_key: Optional[str]
    model_name: str
    model_timeout_sec: float
    workspace_root: Path
    skills_dir: Path
    commands_dir: Path
    plugins_dir: Path
    mcp_servers_path: Path
    sessions_db_path: Path
    memory_db_path: Path
    approvals_db_path: Path
    traces_db_path: Path
    prompts_dir: Path
    skills_state_path: Path
    channel_policies_path: Path
    api_auth_token: Optional[str] = None
    api_readonly_token: Optional[str] = None
    # Comma-separated browser origins allowed to call /api (e.g. the Expo web
    # target). Empty = no CORS headers at all; native apps do not need this.
    cors_allow_origins: str = ""
    whatsapp_verify_token: Optional[str] = None
    whatsapp_access_token: Optional[str] = None
    whatsapp_phone_number_id: Optional[str] = None
    whatsapp_app_secret: Optional[str] = None
    whatsapp_api_version: str = "v21.0"
    whatsapp_allowed_senders: Optional[str] = None
    # Baileys WhatsApp Gateway
    baileys_gateway_url: Optional[str] = None
    baileys_gateway_token: Optional[str] = None
    # Web tools
    web_search_url: str = "https://html.duckduckgo.com/html/"
    web_search_provider: str = "duckduckgo"
    brave_search_api_key: Optional[str] = None
    web_fetch_max_chars: int = 8000
    web_timeout_sec: float = 15.0
    # Embeddings / hybrid memory
    embeddings_model: str = ""
    embeddings_base_url: Optional[str] = None
    embeddings_timeout_sec: float = 20.0
    # Auto-memory extraction after a run (one extra model call per turn)
    auto_memory_enabled: bool = False
    # Cost & budget guard (0 = unlimited)
    model_prices_json: str = ""
    max_run_tokens: int = 0
    max_day_tokens: int = 0
    max_run_cost_usd: float = 0.0
    max_day_cost_usd: float = 0.0
    # Scheduler / proactive jobs
    scheduler_enabled: bool = False
    scheduler_db_path: Path = Path("data/scheduler.db")
    thinking_mode: str = "off"  # off | low | medium | high (sent as reasoning_effort)
    approval_mode: str = "ask"  # ask | auto_write | autopilot
    default_mode: str = ""  # plan | brief | guided | auto (empty = derived from approval_mode)
    default_worker: str = ""  # auto | general | researcher | coder | ... (empty = auto)
    worker_router_model: str = ""
    vision_model: str = ""
    attachments_dir: Path = Path("data/attachments")
    # Web voice chat (mic button + spoken replies)
    voice_enabled: bool = True
    voice_gender: str = "female"  # female | male
    # Server-side speech (Phase 3): STT for channel voice notes, TTS for playback
    voice_stt_provider: str = "transcribe"  # transcribe | whisper
    voice_stt_language: str = "th"
    voice_stt_url: str = ""  # OpenAI-compatible /v1/audio/transcriptions (whisper)
    voice_stt_api_key: Optional[str] = None
    voice_stt_model: str = "whisper-1"
    voice_tts_provider: str = "edge"
    voice_tts_voice: str = ""  # empty = pick from voice_gender
    voice_tts_rate: str = "+0%"
    voice_tts_pitch: str = "+0%"
    voice_aws_region: str = "us-east-1"
    voice_transcribe_bucket: str = ""
    voice_whatsapp_reply: str = "text"  # text | voice | both
    voice_web_engine: str = "browser"  # browser | server
    scheduler_utc_offset_hours: int = 7
    scheduler_poll_sec: int = 30
    enable_terminal: bool = True
    # Remote-SSH workspace & node mesh (official NONEIT_* contract)
    node_id: str = ""
    nodes_dir: str = ""
    ssh_config_path: Path = Path("~/.ssh/config")
    ssh_connect_timeout_sec: float = 5.0
    ssh_known_hosts: str = "none"
    win_posix_shell: str = ""

    @classmethod
    def from_env(cls) -> "AppSettings":
        """Build settings from the current process environment."""
        return cls(
            app_name=os.getenv("APP_NAME", "NoneIT Agent"),
            app_env=os.getenv("APP_ENV", "development"),
            app_host=os.getenv("APP_HOST", "127.0.0.1"),
            app_port=int(os.getenv("APP_PORT", "8000")),
            model_base_url=(
                os.getenv("BEDROCK_PROXY_URL")
                or os.getenv("MODEL_BASE_URL")
                or "http://127.0.0.1:11434/v1"
            ).rstrip("/"),
            model_api_key=os.getenv("MODEL_API_KEY") or None,
            model_name=os.getenv("MODEL_NAME", ""),
            model_timeout_sec=float(os.getenv("MODEL_TIMEOUT_SEC", "300")),
            thinking_mode=os.getenv("THINKING_MODE", "off").strip().lower(),
            approval_mode=(os.getenv("APPROVAL_MODE", "ask").strip().lower() or "ask"),
            default_mode=os.getenv("DEFAULT_WORK_MODE", "").strip().lower(),
            default_worker=os.getenv("DEFAULT_WORKER", "").strip().lower(),
            worker_router_model=os.getenv("WORKER_ROUTER_MODEL", "").strip(),
            vision_model=os.getenv("VISION_MODEL", "").strip(),
            attachments_dir=Path(os.getenv("ATTACHMENTS_DIR", "data/attachments")),
            voice_enabled=_as_bool(os.getenv("VOICE_ENABLED", "true"), True),
            voice_gender=(os.getenv("VOICE_GENDER", "female").strip().lower() or "female"),
            voice_stt_provider=(
                os.getenv("VOICE_STT_PROVIDER", "transcribe").strip().lower() or "transcribe"
            ),
            voice_stt_language=(os.getenv("VOICE_STT_LANGUAGE", "th").strip().lower() or "th"),
            voice_stt_url=os.getenv("VOICE_STT_URL", "").strip(),
            voice_stt_api_key=os.getenv("VOICE_STT_API_KEY") or None,
            voice_stt_model=(os.getenv("VOICE_STT_MODEL", "whisper-1").strip() or "whisper-1"),
            voice_tts_provider=(
                os.getenv("VOICE_TTS_PROVIDER", "edge").strip().lower() or "edge"
            ),
            voice_tts_voice=os.getenv("VOICE_TTS_VOICE", "").strip(),
            voice_tts_rate=(os.getenv("VOICE_TTS_RATE", "+0%").strip() or "+0%"),
            voice_tts_pitch=(os.getenv("VOICE_TTS_PITCH", "+0%").strip() or "+0%"),
            voice_aws_region=(
                os.getenv("VOICE_AWS_REGION")
                or os.getenv("AWS_DEFAULT_REGION")
                or os.getenv("AWS_REGION")
                or "us-east-1"
            ).strip(),
            voice_transcribe_bucket=os.getenv("VOICE_TRANSCRIBE_BUCKET", "").strip(),
            voice_whatsapp_reply=(
                os.getenv("VOICE_WHATSAPP_REPLY", "text").strip().lower() or "text"
            ),
            voice_web_engine=(
                os.getenv("VOICE_WEB_ENGINE", "browser").strip().lower() or "browser"
            ),
            workspace_root=_env_path(
                "NONEIT_WORKSPACE_ROOT", os.getenv("WORKSPACE_ROOT", ".")
            ),
            skills_dir=_env_path("SKILLS_DIR", "skills"),
            commands_dir=_env_path("COMMANDS_DIR", "data/commands"),
            plugins_dir=_env_path("PLUGINS_DIR", "plugins"),
            mcp_servers_path=Path(
                os.getenv("MCP_SERVERS_PATH", "data/mcp_servers.json")
            ),
            sessions_db_path=Path(
                os.getenv("SESSIONS_DB_PATH", "data/sessions.db")
            ),
            memory_db_path=Path(
                os.getenv("MEMORY_DB_PATH", "data/memory.db")
            ),
            approvals_db_path=Path(
                os.getenv("APPROVALS_DB_PATH", "data/approvals.db")
            ),
            traces_db_path=Path(os.getenv("TRACES_DB_PATH", "data/traces.db")),
            prompts_dir=Path(os.getenv("PROMPTS_DIR", "data/prompts")).resolve(),
            skills_state_path=_env_path(
                "SKILLS_STATE_PATH", "data/skills_state.json"
            ),
            channel_policies_path=_env_path(
                "CHANNEL_POLICIES_PATH", "data/channel_policies.yaml"
            ),
            api_auth_token=os.getenv("PAR_API_TOKEN") or None,
            api_readonly_token=os.getenv("PAR_READONLY_TOKEN") or None,
            cors_allow_origins=os.getenv("CORS_ALLOW_ORIGINS", "").strip(),
            whatsapp_verify_token=os.getenv("WHATSAPP_VERIFY_TOKEN") or None,
            whatsapp_access_token=os.getenv("WHATSAPP_ACCESS_TOKEN") or None,
            whatsapp_phone_number_id=os.getenv("WHATSAPP_PHONE_NUMBER_ID") or None,
            whatsapp_app_secret=os.getenv("WHATSAPP_APP_SECRET") or None,
            whatsapp_api_version=os.getenv("WHATSAPP_API_VERSION", "v21.0"),
            whatsapp_allowed_senders=os.getenv("WHATSAPP_ALLOWED_SENDERS") or None,
            baileys_gateway_url=os.getenv("BAILEYS_GATEWAY_URL") or None,
            baileys_gateway_token=os.getenv("BAILEYS_GATEWAY_TOKEN") or None,
            web_search_url=os.getenv(
                "WEB_SEARCH_URL", "https://html.duckduckgo.com/html/"
            ),
            web_search_provider=(
                os.getenv("WEB_SEARCH_PROVIDER", "").strip().lower()
                or ("brave" if os.getenv("BRAVE_SEARCH_API_KEY") else "duckduckgo")
            ),
            brave_search_api_key=os.getenv("BRAVE_SEARCH_API_KEY") or None,
            web_fetch_max_chars=int(os.getenv("WEB_FETCH_MAX_CHARS", "8000")),
            web_timeout_sec=float(os.getenv("WEB_TIMEOUT_SEC", "15")),
            embeddings_model=os.getenv("EMBEDDINGS_MODEL", ""),
            embeddings_base_url=os.getenv("EMBEDDINGS_BASE_URL") or None,
            embeddings_timeout_sec=float(os.getenv("EMBEDDINGS_TIMEOUT_SEC", "20")),
            auto_memory_enabled=_as_bool(os.getenv("AUTO_MEMORY_ENABLED", "false"), False),
            model_prices_json=os.getenv("MODEL_PRICES_JSON", ""),
            max_run_tokens=int(os.getenv("MAX_RUN_TOKENS", "0")),
            max_day_tokens=int(os.getenv("MAX_DAY_TOKENS", "0")),
            max_run_cost_usd=float(os.getenv("MAX_RUN_COST_USD", "0")),
            max_day_cost_usd=float(os.getenv("MAX_DAY_COST_USD", "0")),
            scheduler_enabled=_as_bool(os.getenv("SCHEDULER_ENABLED", "false"), False),
            scheduler_db_path=Path(
                os.getenv("SCHEDULER_DB_PATH", "data/scheduler.db")
            ),
            scheduler_utc_offset_hours=int(os.getenv("SCHEDULER_UTC_OFFSET_HOURS", "7")),
            scheduler_poll_sec=max(5, int(os.getenv("SCHEDULER_POLL_SEC", "30"))),
            enable_terminal=_as_bool(os.getenv("ENABLE_TERMINAL", "true"), True),
            node_id=(
                os.getenv("NONEIT_NODE_ID")
                or os.getenv("SSOT_NODE_ID")
                or ""
            ).strip(),
            nodes_dir=os.getenv("NONEIT_NODES_DIR", "").strip(),
            ssh_config_path=_optional_env_path(
                "NONEIT_SSH_CONFIG_PATH", "~/.ssh/config"
            ),
            ssh_connect_timeout_sec=float(
                os.getenv("NONEIT_SSH_CONNECT_TIMEOUT", "5.0")
            ),
            ssh_known_hosts=(
                os.getenv("NONEIT_SSH_KNOWN_HOSTS", "none").strip() or "none"
            ),
            win_posix_shell=os.getenv("NONEIT_WIN_POSIX_SHELL", "").strip(),
        )


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return the process-wide settings snapshot (env + runtime overrides)."""
    from app.settings_store import apply_overrides

    return apply_overrides(AppSettings.from_env())


def validate_settings(settings: Optional[AppSettings] = None) -> AppSettings:
    """Validate critical runtime settings and ensure data directories exist."""
    cfg = settings or get_settings()
    if cfg.thinking_mode not in {"off", "low", "medium", "high"}:
        raise ValueError(
            f"Invalid THINKING_MODE '{cfg.thinking_mode}': "
            "must be one of off, low, medium, high"
        )
    if cfg.approval_mode not in {"ask", "auto_write", "autopilot"}:
        raise ValueError(
            f"Invalid APPROVAL_MODE '{cfg.approval_mode}': "
            "must be one of ask, auto_write, autopilot"
        )
    if cfg.voice_gender not in {"female", "male"}:
        raise ValueError(
            f"Invalid VOICE_GENDER '{cfg.voice_gender}': must be one of female, male"
        )
    for name, value, allowed in (
        ("VOICE_STT_PROVIDER", cfg.voice_stt_provider, {"transcribe", "whisper"}),
        ("VOICE_TTS_PROVIDER", cfg.voice_tts_provider, {"edge", "gtts"}),
        ("VOICE_WHATSAPP_REPLY", cfg.voice_whatsapp_reply, {"text", "voice", "both"}),
        ("VOICE_WEB_ENGINE", cfg.voice_web_engine, {"browser", "server"}),
    ):
        if value not in allowed:
            raise ValueError(
                f"Invalid {name} '{value}': must be one of {', '.join(sorted(allowed))}"
            )
    if not (
        cfg.model_base_url.startswith("http://")
        or cfg.model_base_url.startswith("https://")
    ):
        raise ValueError(
            f"Invalid MODEL_BASE_URL '{cfg.model_base_url}': must start with http:// or https://"
        )
    if not (1 <= cfg.app_port <= 65535):
        raise ValueError(f"Invalid APP_PORT {cfg.app_port}: must be between 1 and 65535")
    if cfg.app_env.lower() == "production" and not cfg.api_auth_token:
        raise ValueError(
            "PAR_API_TOKEN must be set when APP_ENV=production."
        )
    for db_path in (
        cfg.sessions_db_path,
        cfg.memory_db_path,
        cfg.approvals_db_path,
        cfg.traces_db_path,
        cfg.mcp_servers_path,
    ):
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return cfg

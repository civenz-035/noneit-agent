"""Standalone GUI settings routes: LLM providers & standard runtime settings."""
import time
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.security import Role, require_auth
from app.settings_store import (
    CATALOG,
    THINKING_LEVELS,
    clear_override,
    load_overrides,
    set_override,
)

router = APIRouter()

PROVIDER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "openai",
        "name": "OpenAI",
        "kind": "cloud",
        "base_url": "https://api.openai.com/v1",
        "requires_key": True,
        "default_model": "gpt-4.1-mini",
        "key_url": "https://platform.openai.com/api-keys",
        "description": "GPT-4.1 / GPT-4o / o3 via official OpenAI API",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "kind": "cloud",
        "base_url": "https://openrouter.ai/api/v1",
        "requires_key": True,
        "default_model": "anthropic/claude-sonnet-4",
        "key_url": "https://openrouter.ai/keys",
        "description": "Single API key for Claude, GPT, Gemini, DeepSeek, Llama & free models",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "kind": "cloud",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "requires_key": True,
        "default_model": "gemini-2.5-flash",
        "key_url": "https://aistudio.google.com/apikey",
        "description": "Gemini OpenAI-compatible endpoint via Google AI Studio key",
    },
    {
        "id": "groq",
        "name": "Groq",
        "kind": "cloud",
        "base_url": "https://api.groq.com/openai/v1",
        "requires_key": True,
        "default_model": "llama-3.3-70b-versatile",
        "key_url": "https://console.groq.com/keys",
        "description": "Ultra-fast inference for Llama, Qwen & Mixtral",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "kind": "cloud",
        "base_url": "https://api.deepseek.com/v1",
        "requires_key": True,
        "default_model": "deepseek-chat",
        "key_url": "https://platform.deepseek.com/api_keys",
        "description": "DeepSeek V3 / R1 official API",
    },
    {
        "id": "ollama",
        "name": "Ollama (Local)",
        "kind": "local",
        "base_url": "http://127.0.0.1:11434/v1",
        "requires_key": False,
        "default_model": "qwen2.5-coder:7b",
        "key_url": "https://ollama.com/download",
        "description": "Run local open-weight models completely offline",
    },
    {
        "id": "lmstudio",
        "name": "LM Studio (Local)",
        "kind": "local",
        "base_url": "http://127.0.0.1:1234/v1",
        "requires_key": False,
        "default_model": "",
        "key_url": "https://lmstudio.ai/",
        "description": "Local GUI model server with OpenAI-compatible endpoint",
    },
    {
        "id": "bedrock_proxy",
        "name": "Bedrock Proxy",
        "kind": "proxy",
        "base_url": "http://127.0.0.1:4098",
        "requires_key": False,
        "default_model": "deepseek.v3.1",
        "key_url": "",
        "description": "Self-hosted Bedrock Mantle OpenAI-compatible proxy",
    },
    {
        "id": "custom",
        "name": "Custom OpenAI-Compatible",
        "kind": "custom",
        "base_url": "",
        "requires_key": False,
        "default_model": "",
        "key_url": "",
        "description": "vLLM, LiteLLM, Azure proxy, Together, Fireworks, or any /v1 endpoint",
    },
]

_OVERVIEW_ENVS = (
    "DEFAULT_WORK_MODE",
    "DEFAULT_WORKER",
    "WORKER_ROUTER_MODEL",
    "WEB_SEARCH_PROVIDER",
    "BRAVE_SEARCH_API_KEY",
    "WEB_FETCH_MAX_CHARS",
    "EMBEDDINGS_MODEL",
    "EMBEDDINGS_BASE_URL",
    "AUTO_MEMORY_ENABLED",
    "MAX_RUN_TOKENS",
    "MAX_DAY_TOKENS",
    "MAX_RUN_COST_USD",
    "MAX_DAY_COST_USD",
    "SCHEDULER_ENABLED",
    "SCHEDULER_UTC_OFFSET_HOURS",
    "ENABLE_TERMINAL",
    "WORKSPACE_ROOT",
    "APP_HOST",
    "APP_PORT",
)


def _mask_secret(value: Optional[str]) -> Dict[str, Any]:
    if not value:
        return {"set": False, "preview": ""}
    tail = value[-4:] if len(value) > 4 else ""
    return {"set": True, "preview": f"••••{tail}" if tail else "••••"}


def _models_url(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    lower = clean.lower()
    if lower.endswith(("/v1", "/openai", "/v1beta/openai", "/api/v1")):
        return f"{clean}/models"
    return f"{clean}/v1/models"


def _detect_preset(base_url: str) -> str:
    norm = (base_url or "").strip().rstrip("/").lower()
    for preset in PROVIDER_PRESETS:
        target = preset["base_url"].rstrip("/").lower()
        if target and norm == target:
            return preset["id"]
    return "custom"


def _provider_state() -> Dict[str, Any]:
    cfg = get_settings()
    overrides = load_overrides()
    configured = bool(cfg.model_base_url and (cfg.model_name or cfg.model_api_key))
    return {
        "presets": PROVIDER_PRESETS,
        "active": {
            "preset": _detect_preset(cfg.model_base_url),
            "base_url": cfg.model_base_url,
            "model_name": cfg.model_name,
            "timeout_sec": cfg.model_timeout_sec,
            "thinking_mode": cfg.thinking_mode,
            "thinking_levels": list(THINKING_LEVELS),
            "api_key": _mask_secret(cfg.model_api_key),
            "configured": configured,
            "needs_setup": not bool(cfg.model_name),
            "sources": {
                "base_url": "override" if "MODEL_BASE_URL" in overrides else "env",
                "api_key": "override" if "MODEL_API_KEY" in overrides else "env",
                "model_name": "override" if "MODEL_NAME" in overrides else "env",
                "thinking_mode": "override" if "THINKING_MODE" in overrides else "env",
            },
        },
    }


class ProviderUpdateRequest(BaseModel):
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    clear_api_key: bool = False
    model_name: Optional[str] = None
    timeout_sec: Optional[float] = None
    thinking_mode: Optional[str] = None
    reset: bool = False


class ProviderTestRequest(BaseModel):
    base_url: str
    api_key: Optional[str] = None
    use_saved_key: bool = True
    timeout_sec: float = 15.0


class OverviewUpdateRequest(BaseModel):
    values: Dict[str, Any] = {}
    reset_keys: List[str] = []


@router.get("/settings/providers")
async def get_provider_settings(
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    return _provider_state()


@router.post("/settings/providers")
async def save_provider_settings(
    payload: ProviderUpdateRequest,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    if payload.reset:
        for env_name in (
            "MODEL_BASE_URL",
            "MODEL_API_KEY",
            "MODEL_NAME",
            "MODEL_TIMEOUT_SEC",
            "THINKING_MODE",
        ):
            clear_override(env_name)
        get_settings.cache_clear()
        return _provider_state()

    if payload.base_url is not None:
        url = payload.base_url.strip().rstrip("/")
        if not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(
                status_code=400,
                detail="Base URL must start with http:// or https://",
            )
        set_override("MODEL_BASE_URL", url)

    if payload.clear_api_key:
        set_override("MODEL_API_KEY", "")
    elif payload.api_key is not None and payload.api_key.strip() != "":
        set_override("MODEL_API_KEY", payload.api_key.strip())

    if payload.model_name is not None:
        set_override("MODEL_NAME", payload.model_name.strip())

    if payload.timeout_sec is not None:
        if not 5 <= payload.timeout_sec <= 1800:
            raise HTTPException(
                status_code=400,
                detail="timeout_sec must be between 5 and 1800",
            )
        set_override("MODEL_TIMEOUT_SEC", str(payload.timeout_sec))

    if payload.thinking_mode is not None:
        mode = payload.thinking_mode.strip().lower()
        if mode not in THINKING_LEVELS:
            raise HTTPException(
                status_code=400,
                detail=f"thinking_mode must be one of {', '.join(THINKING_LEVELS)}",
            )
        set_override("THINKING_MODE", mode)

    get_settings.cache_clear()
    return _provider_state()


@router.post("/settings/providers/test")
async def test_provider_connection(
    payload: ProviderTestRequest,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    base_url = payload.base_url.strip().rstrip("/")
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise HTTPException(
            status_code=400,
            detail="Base URL must start with http:// or https://",
        )

    api_key = (payload.api_key or "").strip()
    if not api_key and payload.use_saved_key:
        api_key = get_settings().model_api_key or ""

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    target = _models_url(base_url)
    started = time.perf_counter()
    timeout = max(3.0, min(60.0, float(payload.timeout_sec)))

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(target, headers=headers)
    except httpx.RequestError as exc:
        return {
            "ok": False,
            "url": target,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models": [],
            "error": str(exc),
        }

    latency_ms = int((time.perf_counter() - started) * 1000)
    if resp.status_code >= 400:
        snippet = resp.text[:240].strip()
        return {
            "ok": False,
            "url": target,
            "status_code": resp.status_code,
            "latency_ms": latency_ms,
            "models": [],
            "error": f"HTTP {resp.status_code}: {snippet or resp.reason_phrase}",
        }

    models: List[str] = []
    try:
        body = resp.json()
        data = body.get("data") if isinstance(body, dict) else body
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("id"):
                    models.append(str(item["id"]))
                elif isinstance(item, str):
                    models.append(item)
    except ValueError:
        return {
            "ok": False,
            "url": target,
            "latency_ms": latency_ms,
            "models": [],
            "error": "Endpoint responded, but JSON was invalid.",
        }

    models.sort()
    return {
        "ok": True,
        "url": target,
        "status_code": resp.status_code,
        "latency_ms": latency_ms,
        "models": models[:200],
        "model_count": len(models),
    }


def _overview_payload() -> Dict[str, Any]:
    cfg = get_settings()
    overrides = load_overrides()
    specs_by_env = {spec.env: spec for spec in CATALOG}
    items: List[Dict[str, Any]] = []
    for env_name in _OVERVIEW_ENVS:
        spec = specs_by_env.get(env_name)
        if spec is None:
            continue
        raw = getattr(cfg, spec.attr, None)
        if spec.secret:
            value: Any = ""
            secret_state = _mask_secret(str(raw) if raw else None)
        else:
            value = str(raw) if spec.kind == "path" and raw is not None else raw
            secret_state = None
        items.append(
            {
                "env": spec.env,
                "kind": spec.kind,
                "group": spec.group,
                "help": spec.help,
                "choices": list(spec.choices),
                "secret": spec.secret,
                "restart": spec.restart,
                "value": value,
                "secret_state": secret_state,
                "source": "override" if spec.env in overrides else "env",
            }
        )
    return {
        "items": items,
        "auth_enabled": bool(cfg.api_auth_token),
    }


@router.get("/settings/overview")
async def get_settings_overview(
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    return _overview_payload()


@router.post("/settings/overview")
async def update_settings_overview(
    payload: OverviewUpdateRequest,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    allowed = set(_OVERVIEW_ENVS)
    specs_by_env = {spec.env: spec for spec in CATALOG}

    for env_name in payload.reset_keys:
        if env_name in allowed:
            clear_override(env_name)

    for env_name, raw_value in payload.values.items():
        if env_name not in allowed:
            continue
        spec = specs_by_env.get(env_name)
        if spec is None:
            continue
        if spec.secret:
            text = str(raw_value or "").strip()
            if text == "":
                continue
            set_override(env_name, text)
        elif spec.kind == "bool":
            if isinstance(raw_value, bool):
                set_override(env_name, "true" if raw_value else "false")
            else:
                set_override(
                    env_name,
                    "true"
                    if str(raw_value).strip().lower() in {"1", "true", "yes", "on"}
                    else "false",
                )
        elif spec.kind == "int":
            try:
                int(str(raw_value).strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail=f"{env_name} must be an integer"
                ) from exc
            set_override(env_name, str(raw_value).strip())
        elif spec.kind == "float":
            try:
                float(str(raw_value).strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail=f"{env_name} must be a number"
                ) from exc
            set_override(env_name, str(raw_value).strip())
        elif spec.kind == "choice":
            choice = str(raw_value).strip().lower()
            if spec.choices and choice not in spec.choices:
                raise HTTPException(
                    status_code=400,
                    detail=f"{env_name} must be one of {', '.join(spec.choices)}",
                )
            set_override(env_name, choice)
        else:
            set_override(env_name, str(raw_value).strip())

    get_settings.cache_clear()
    return _overview_payload()

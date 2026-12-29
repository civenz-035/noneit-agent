"""Configuration resolution for the `par` CLI.

Resolution follows docs/_docs/SHARED_API.md:
- URL: --url -> PAR_URL / NONEIT_URL -> NONEIT_NODE_FILE (if set) -> local .env -> http://127.0.0.1:8000
- Token: --token -> PAR_TOKEN / PAR_API_TOKEN -> ~/.config/par/token -> local .env
- Model: --model -> PAR_MODEL

Tokens are never written to disk by this module.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

DEFAULT_URL = "http://127.0.0.1:8000"

_ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_VAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")
_VAR_SIMPLE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(ValueError):
    """Raised when CLI configuration cannot be resolved."""


@dataclass(frozen=True)
class ParConfig:
    url: str
    token: str = ""
    model: str | None = None

    @property
    def has_token(self) -> bool:
        return bool(self.token)


def _strip_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _strip_inline_comment(value: str) -> str:
    quote: str | None = None
    for idx, char in enumerate(value):
        if char in ("'", '"'):
            if quote is None:
                quote = char
            elif quote == char:
                quote = None
        elif char == "#" and quote is None and (idx == 0 or value[idx - 1].isspace()):
            return value[:idx].rstrip()
    return value.strip()


def _expand_vars(value: str, env: Mapping[str, str]) -> str:
    def _replace_default(match: re.Match) -> str:
        name, fallback = match.group(1), match.group(2)
        found = env.get(name, "")
        return found if found else _expand_vars(fallback, env)

    expanded = _VAR_DEFAULT_RE.sub(_replace_default, value)
    return _VAR_SIMPLE_RE.sub(lambda m: env.get(m.group(1), ""), expanded)


def parse_env_file(path: Path, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Parse a simple KEY=VALUE dotenv file without executing it."""
    parsed: dict[str, str] = dict(base_env or {})
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return parsed
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_LINE_RE.match(stripped)
        if not match:
            continue
        key, raw_value = match.group(1), match.group(2)
        value = _strip_quotes(_strip_inline_comment(raw_value))
        parsed[key] = _expand_vars(value, parsed)
    return parsed


def _node_file_url(path: Path, environ: Mapping[str, str]) -> str | None:
    if not path.is_file():
        return None
    values = parse_env_file(path, environ)
    for key in ("PAR_URL", "NONEIT_URL", "AGENT_URL", "APP_URL"):
        candidate = values.get(key, "").strip()
        if candidate:
            return candidate
    host = ""
    for key in ("NODE_IP", "NODE_HOST", "TAILSCALE_IP", "HOST", "IP"):
        candidate = values.get(key, "").strip()
        if candidate:
            host = candidate
            break
    if not host:
        return None
    port = ""
    for key in ("APP_PORT", "AGENT_PORT", "PAR_PORT", "PORT"):
        candidate = values.get(key, "").strip()
        if candidate:
            port = candidate
            break
    if "://" in host:
        return host
    return f"http://{host}:{port or '8000'}"


def _node_file_url_from_env(environ: Mapping[str, str]) -> str | None:
    raw = environ.get("NONEIT_NODE_FILE", "").strip() or os.environ.get("NONEIT_NODE_FILE", "").strip()
    if not raw:
        return None
    return _node_file_url(Path(raw).expanduser(), environ)


def _local_dotenv_url(cwd: Path | None, environ: Mapping[str, str]) -> str | None:
    root = Path.cwd() if cwd is None else Path(cwd)
    env_path = root / ".env"
    if not env_path.is_file():
        return None
    values = parse_env_file(env_path, environ)
    for key in ("PAR_URL", "NONEIT_URL", "AGENT_URL", "APP_URL"):
        candidate = values.get(key, "").strip()
        if candidate:
            return candidate
    host = values.get("APP_HOST", "").strip()
    port = values.get("APP_PORT", "").strip()
    if host or port:
        if host in ("", "0.0.0.0", "::"):
            host = "127.0.0.1"
        elif ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{port or '8000'}"
    return None


def normalize_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ConfigError("Server URL is empty")
    if "://" not in value:
        value = f"http://{value}"
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https"):
        raise ConfigError("Server URL must start with http:// or https://")
    if not parts.netloc:
        raise ConfigError("Server URL is missing a host")
    if parts.username or parts.password:
        raise ConfigError("Server URL must not include credentials; use --token or PAR_API_TOKEN")
    if parts.query or parts.fragment:
        raise ConfigError("Server URL must not include a query string or fragment")
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def resolve_url(
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> str:
    env = os.environ if environ is None else environ
    if explicit and explicit.strip():
        return normalize_url(explicit)
    for key in ("PAR_URL", "NONEIT_URL"):
        candidate = env.get(key, "").strip()
        if candidate:
            return normalize_url(candidate)
    node_file_candidate = _node_file_url_from_env(env)
    if node_file_candidate:
        return normalize_url(node_file_candidate)
    dotenv_candidate = _local_dotenv_url(cwd, env)
    if dotenv_candidate:
        return normalize_url(dotenv_candidate)
    return normalize_url(DEFAULT_URL)


def _read_token_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _local_dotenv_token(cwd: Path | None, environ: Mapping[str, str]) -> str:
    root = Path.cwd() if cwd is None else Path(cwd)
    env_path = root / ".env"
    if not env_path.is_file():
        return ""
    values = parse_env_file(env_path, environ)
    for key in ("PAR_API_TOKEN", "PAR_TOKEN", "PAR_READONLY_TOKEN"):
        candidate = values.get(key, "").strip()
        if candidate:
            return candidate
    return ""


def resolve_token(
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
) -> str:
    env = os.environ if environ is None else environ
    if explicit and explicit.strip():
        return explicit.strip()
    for key in ("PAR_TOKEN", "PAR_API_TOKEN", "PAR_READONLY_TOKEN"):
        candidate = env.get(key, "").strip()
        if candidate:
            return candidate
    base_home = Path.home() if home is None else Path(home)
    file_token = _read_token_file(base_home / ".config" / "par" / "token")
    if file_token:
        return file_token
    return _local_dotenv_token(cwd, env)


def resolve_model(
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    env = os.environ if environ is None else environ
    if explicit and explicit.strip():
        return explicit.strip()
    candidate = env.get("PAR_MODEL", "").strip()
    return candidate or None


def load_config(
    url: str | None = None,
    token: str | None = None,
    model: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
) -> ParConfig:
    env = os.environ if environ is None else environ
    return ParConfig(
        url=resolve_url(url, env, cwd=cwd),
        token=resolve_token(token, env, cwd=cwd, home=home),
        model=resolve_model(model, env),
    )

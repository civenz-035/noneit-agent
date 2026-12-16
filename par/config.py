"""Configuration resolution for the `par` CLI (flags, env, SSOT, local files)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

DEFAULT_URL = "http://100.119.5.0:8000"
_ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.+?)\s*$")
_VAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")


def _resolve_ssot_dir() -> Path:
    env_ssot = os.environ.get("SSOT", "").strip()
    if env_ssot:
        return Path(env_ssot).expanduser()
    return Path.home() / "ssot"


def _read_dice_lab_ip_from_ssot() -> Optional[str]:
    node_file = _resolve_ssot_dir() / "bootstrap" / "nodes" / "dice-lab.node.env"
    if not node_file.is_file():
        return None
    for line in node_file.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _ENV_LINE_RE.match(line.strip())
        if not match or match.group(1) != "NODE_DICE_LAB_IP":
            continue
        raw = match.group(2).strip().strip("\"'")
        default = _VAR_DEFAULT_RE.search(raw)
        return (default.group(2) if default else raw).strip() or None
    return None


def resolve_base_url(cli_url: Optional[str] = None) -> str:
    if cli_url:
        return cli_url.rstrip("/")
    for var in ("PAR_URL", "PA_URL"):
        value = os.environ.get(var, "").strip()
        if value:
            return value.rstrip("/")
    ip = _read_dice_lab_ip_from_ssot()
    if ip:
        port = os.environ.get("PAR_PORT") or os.environ.get("PA_PORT") or "8000"
        return f"http://{ip}:{port.strip()}"
    return DEFAULT_URL


def _read_token_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace").strip()


def resolve_token(cli_token: Optional[str] = None) -> str:
    if cli_token:
        return cli_token.strip()
    for var in ("PAR_TOKEN", "PAR_API_TOKEN", "PA_TOKEN"):
        value = os.environ.get(var, "").strip()
        if value:
            return value
    for candidate in (
        Path.home() / ".config" / "par" / "token",
        Path.home() / ".config" / "pa" / "token",
    ):
        value = _read_token_file(candidate)
        if value:
            return value
    local_env = Path.cwd() / ".env"
    if local_env.is_file():
        for line in local_env.read_text(encoding="utf-8", errors="replace").splitlines():
            match = _ENV_LINE_RE.match(line.strip())
            if match and match.group(1) == "PAR_API_TOKEN":
                return match.group(2).strip().strip("\"'")
    return ""


def resolve_model(cli_model: Optional[str] = None) -> Optional[str]:
    if cli_model:
        return cli_model
    value = os.environ.get("PAR_MODEL", "").strip()
    return value or None

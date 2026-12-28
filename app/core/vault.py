"""Encrypted secret vault with non-sensitive metadata and safe placeholders.

Secrets are encrypted at rest with Fernet and are never returned in plaintext by
the HTTP API. Metadata (description, timestamps, length) stays in the clear.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken

VAULT_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
PLACEHOLDER_RE = re.compile(r"\$\{VAULT:([A-Z][A-Z0-9_]{0,63})\}")
MAX_DESCRIPTION_LEN = 200
DEFAULT_STORE_PATH = "data/vault.json"

_LOCK = threading.RLock()


class VaultError(Exception):
    """Base error for vault operations."""


class VaultValidationError(VaultError):
    """Raised when a key, value or description is invalid."""


class VaultNotFoundError(VaultError):
    """Raised when a requested vault key does not exist."""


def normalize_vault_key(raw: Any) -> str:
    if not isinstance(raw, str):
        raise VaultValidationError("Vault key must be a string")
    key = raw.strip().upper()
    if not VAULT_KEY_RE.match(key):
        raise VaultValidationError(
            "Invalid vault key: use A-Z, 0-9 and underscores, starting with a letter (max 64 chars)"
        )
    return key


def _validate_description(description: Optional[str]) -> str:
    if description is None:
        return ""
    if not isinstance(description, str):
        raise VaultValidationError("Description must be a string")
    text = description.strip()
    if len(text) > MAX_DESCRIPTION_LEN:
        raise VaultValidationError(
            f"Description must be at most {MAX_DESCRIPTION_LEN} characters"
        )
    return text


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_vault_store_path() -> Path:
    """Resolve the vault file from VAULT_STORE_PATH (default data/vault.json)."""
    raw = (os.getenv("VAULT_STORE_PATH") or DEFAULT_STORE_PATH).strip()
    return Path(raw).expanduser()


def _key_file_path(store_path: Path) -> Path:
    return store_path.with_name(store_path.name + ".key")


def _write_private_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_fernet(store_path: Path) -> Fernet:
    env_key = (os.getenv("VAULT_ENCRYPTION_KEY") or "").strip()
    if env_key:
        try:
            return Fernet(env_key.encode("utf-8"))
        except Exception as exc:  # pragma: no cover - misconfiguration
            raise VaultError("VAULT_ENCRYPTION_KEY is not a valid Fernet key") from exc

    key_path = _key_file_path(store_path)
    if key_path.is_file():
        raw = key_path.read_bytes().strip()
    else:
        raw = Fernet.generate_key()
        _write_private_bytes(key_path, raw)
    try:
        return Fernet(raw)
    except Exception as exc:  # pragma: no cover - corrupted key file
        raise VaultError("Vault key file is invalid") from exc


def _empty_store() -> Dict[str, Any]:
    return {"version": 1, "items": {}}


def _load_store(store_path: Path) -> Dict[str, Any]:
    if not store_path.is_file():
        return _empty_store()
    try:
        data = json.loads(store_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VaultError("Vault store is unreadable") from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise VaultError("Vault store has an unsupported format")
    data.setdefault("version", 1)
    return data


def _save_store(store_path: Path, data: Dict[str, Any]) -> None:
    encoded = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    _write_private_bytes(store_path, encoded)


def _hint_for_length(length: int) -> str:
    return f"•••••••• ({length} chars)"


def _summary_for_key(key: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    length = int(meta.get("length") or 0)
    return {
        "key": key,
        "description": meta.get("description") or "",
        "updated_at": meta.get("updated_at") or "",
        "length": length,
        "hint": _hint_for_length(length),
        "placeholder": "${VAULT:" + key + "}",
    }


def list_vault_key_summaries() -> List[Dict[str, Any]]:
    """Return non-secret summaries for all keys, sorted by key name."""
    store_path = get_vault_store_path()
    with _LOCK:
        store = _load_store(store_path)
        items = store["items"]
        return [_summary_for_key(key, items[key]) for key in sorted(items)]


def get_secret(key: str) -> Optional[str]:
    """Decrypt and return a secret value, or None when the key is absent."""
    normalized = normalize_vault_key(key)
    store_path = get_vault_store_path()
    with _LOCK:
        store = _load_store(store_path)
        meta = store["items"].get(normalized)
        if not meta:
            return None
        token = meta.get("ciphertext")
        if not token:
            return None
        try:
            return _load_fernet(store_path).decrypt(token.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise VaultError("Vault secret could not be decrypted") from exc


def set_secret(
    key: str,
    value: Optional[str],
    description: Optional[str] = None,
) -> Dict[str, Any]:
    """Create or rotate a secret; with value omitted, update metadata only."""
    normalized = normalize_vault_key(key)
    has_value = value is not None and value != ""
    if has_value and not isinstance(value, str):
        raise VaultValidationError("Secret value must be a string")
    if has_value and not value.strip():
        raise VaultValidationError("Secret value must not be empty")

    store_path = get_vault_store_path()
    with _LOCK:
        store = _load_store(store_path)
        items = store["items"]
        existing = items.get(normalized)
        if existing is None and not has_value:
            raise VaultValidationError("Secret value is required when creating a new key")

        now = _now_iso()
        if existing is None:
            meta: Dict[str, Any] = {
                "created_at": now,
                "description": _validate_description(description),
            }
        else:
            meta = dict(existing)
            if description is not None:
                meta["description"] = _validate_description(description)

        if has_value:
            token = _load_fernet(store_path).encrypt(value.encode("utf-8")).decode("utf-8")
            meta["ciphertext"] = token
            meta["length"] = len(value)
        meta["updated_at"] = now
        items[normalized] = meta
        _save_store(store_path, store)
        return _summary_for_key(normalized, meta)


def delete_secret(key: str) -> bool:
    """Delete a key and its metadata. Returns False when the key was absent."""
    normalized = normalize_vault_key(key)
    store_path = get_vault_store_path()
    with _LOCK:
        store = _load_store(store_path)
        if normalized not in store["items"]:
            return False
        del store["items"][normalized]
        _save_store(store_path, store)
        return True


def resolve_vault_placeholders(text: str) -> str:
    """Replace ${VAULT:KEY} references with decrypted values; unknown keys stay."""
    if not isinstance(text, str) or "${VAULT:" not in text:
        return text

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        secret = get_secret(key)
        return secret if secret is not None else match.group(0)

    return PLACEHOLDER_RE.sub(_replace, text)


def vault_status() -> Dict[str, Any]:
    """Describe vault availability without touching or revealing secret values."""
    store_path = get_vault_store_path()
    key_configured = bool((os.getenv("VAULT_ENCRYPTION_KEY") or "").strip()) or _key_file_path(
        store_path
    ).is_file()
    return {
        "available": True,
        "unlocked": key_configured or not store_path.is_file(),
        "store_path": str(store_path),
    }

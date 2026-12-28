"""HTTP API for the encrypted interactive secret vault."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core import vault as vault_core
from app.security import Role, require_auth

router = APIRouter(tags=["vault"])


class VaultUpsertBody(BaseModel):
    value: Optional[str] = None
    description: Optional[str] = Field(default=None, max_length=vault_core.MAX_DESCRIPTION_LEN)


class VaultCreateBody(VaultUpsertBody):
    key: str


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, vault_core.VaultValidationError):
        raise HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, vault_core.VaultNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc))
    raise HTTPException(status_code=500, detail=str(exc))


@router.get("/vault")
def list_vault(_auth: Any = Depends(require_auth(Role.READER))) -> Dict[str, Any]:
    try:
        status = vault_core.vault_status()
        items = vault_core.list_vault_key_summaries()
    except vault_core.VaultError as exc:
        _raise_http(exc)
    return {
        "available": status.get("available", True),
        "unlocked": status.get("unlocked", True),
        "items": items,
    }


@router.put("/vault/{key}")
def upsert_vault_key(
    key: str,
    body: VaultUpsertBody,
    _auth: Any = Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    try:
        item = vault_core.set_secret(key, body.value, body.description)
    except vault_core.VaultError as exc:
        _raise_http(exc)
    return {"ok": True, "item": item}


@router.post("/vault")
def create_vault_key(
    body: VaultCreateBody,
    _auth: Any = Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    try:
        item = vault_core.set_secret(body.key, body.value, body.description)
    except vault_core.VaultError as exc:
        _raise_http(exc)
    return {"ok": True, "item": item}


@router.delete("/vault/{key}")
def delete_vault_key(
    key: str,
    _auth: Any = Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    try:
        normalized = vault_core.normalize_vault_key(key)
        deleted = vault_core.delete_secret(normalized)
    except vault_core.VaultError as exc:
        _raise_http(exc)
    if not deleted:
        raise HTTPException(status_code=404, detail="Vault key not found")
    return {"ok": True, "deleted": normalized}

"""UI proposal routes: store, read, clear, and confirm active design variants."""
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.memory.ui_proposals import get_ui_proposal_store
from app.security import Role, require_auth
from app.tools.builtin.ui_proposals import (
    ProposeUIVariantsArgs,
    apply_variant_content,
    create_backup,
    ensure_not_protected,
    resolve_safe_target,
    restore_backup,
)

router = APIRouter()


class UIProposalResponse(BaseModel):
    """Created proposal acknowledgement."""

    status: str
    proposal_id: str


class ConfirmRequest(BaseModel):
    """Request to apply one proposed variant to its target file."""

    variant_id: str = Field(..., min_length=1)
    target_file_path: str = Field(..., min_length=1)


class ConfirmResponse(BaseModel):
    """Successful apply acknowledgement."""

    status: str
    message: str
    backup_path: Optional[str]
    target_file: str


@router.post(
    "/propose",
    status_code=201,
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def create_proposal(payload: ProposeUIVariantsArgs) -> UIProposalResponse:
    """Validate and store a new set of UI variants for preview."""
    try:
        resolve_safe_target(payload.target_file_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    store = get_ui_proposal_store()
    store.save_proposal(
        payload.target_file_path,
        [v.model_dump() for v in payload.variants],
    )
    proposal = store.get_proposal() or {}
    return UIProposalResponse(status="success", proposal_id=proposal.get("proposal_id", ""))


@router.get(
    "/propose",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def get_proposal() -> Optional[Dict[str, Any]]:
    """Return the active proposal, or null if none."""
    return get_ui_proposal_store().get_proposal()


@router.delete(
    "/propose",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def clear_proposal() -> Dict[str, Any]:
    """Clear the active proposal."""
    get_ui_proposal_store().clear_proposal()
    return {"status": "success"}


@router.post(
    "/confirm",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def confirm_proposal(payload: ConfirmRequest) -> ConfirmResponse:
    """Apply the selected variant to the target file with a backup first."""
    settings = get_settings()
    workspace_root = settings.workspace_root.resolve()
    try:
        target = resolve_safe_target(payload.target_file_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        ensure_not_protected(target)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    proposal = get_ui_proposal_store().get_proposal()
    if proposal is None:
        raise HTTPException(status_code=404, detail="No active UI proposal")
    if proposal.get("target_file_path") != payload.target_file_path:
        raise HTTPException(
            status_code=400,
            detail=(
                "target_file_path does not match the active proposal "
                f"('{proposal.get('target_file_path')}')"
            ),
        )
    variant = next(
        (v for v in proposal.get("variants", []) if v.get("id") == payload.variant_id),
        None,
    )
    if variant is None:
        raise HTTPException(
            status_code=404,
            detail=f"Variant '{payload.variant_id}' not found in the active proposal",
        )

    backup_rel: Optional[str] = None
    backup_abs: Optional[Path] = None
    try:
        backup_rel = create_backup(target, workspace_root)
        if backup_rel:
            backup_abs = workspace_root / backup_rel
        apply_variant_content(target, variant["code_content"])
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"File write protected: {exc}")
    except OSError as exc:
        if backup_abs is not None:
            try:
                restore_backup(backup_abs, target)
            except OSError:
                pass  # report the original write failure either way
        raise HTTPException(status_code=500, detail=f"Write failed: {exc}")

    get_ui_proposal_store().clear_proposal()
    return ConfirmResponse(
        status="success",
        message="UI applied successfully",
        backup_path=backup_rel,
        target_file=payload.target_file_path,
    )

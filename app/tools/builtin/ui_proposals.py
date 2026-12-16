"""Builtin tool for proposing multiple UI design variants for preview."""
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from app.config import get_settings
from app.memory.ui_proposals import UIProposalStore, get_ui_proposal_store
from app.security.policy import RiskLevel
from app.tools.base import BaseTool


class UIVariant(BaseModel):
    """One proposed UI option."""

    id: str = Field(..., min_length=1, description='Unique identifier (e.g., "variant-1").')
    title: str = Field(..., min_length=1, description="Short descriptive title.")
    description: str = Field(..., min_length=1, description="Explanation of the design.")
    code_content: str = Field(..., min_length=1, description="The full HTML/Tailwind code.")


class ProposeUIVariantsArgs(BaseModel):
    """Arguments for proposing UI design variants."""

    target_file_path: str = Field(..., min_length=1, description="Path of the file to be modified.")
    variants: List[UIVariant] = Field(
        ...,
        min_length=2,
        max_length=3,
        description="List of 2-3 proposed options.",
    )


def resolve_safe_target(target_file_path: str, workspace_root: Optional[Path] = None) -> Path:
    """Resolve target_file_path inside the workspace, raising ValueError on traversal."""
    if not target_file_path or not target_file_path.strip():
        raise ValueError("target_file_path is required")
    root = (workspace_root or get_settings().workspace_root).resolve()
    if Path(target_file_path).is_absolute():
        raise ValueError("Access denied: target_file_path must be relative to workspace")
    candidate = (root / target_file_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{target_file_path}' is outside workspace root"
        ) from exc
    return candidate


def ensure_not_protected(target: Path) -> None:
    """Raise PermissionError when target sits in a human-only protected dir."""
    protected = get_settings().prompts_dir.resolve()
    if target == protected or protected in target.parents:
        raise PermissionError(
            "'data/prompts' is write-protected: system prompt files can only be "
            "edited from Settings > Prompt (SOUL.md / AGENTS.md)"
        )


def create_backup(target: Path, workspace_root: Path) -> Optional[str]:
    """Copy an existing file into the timestamped backup dir; None when new."""
    if not target.exists():
        return None
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = workspace_root / ".backups" / "ui-proposals"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"{target.name}.{timestamp}.bak"
    shutil.copy2(target, backup_path)
    return backup_path.relative_to(workspace_root).as_posix()


def apply_variant_content(target: Path, code_content: str) -> None:
    """Overwrite target atomically: write a temp sibling, then os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(code_content)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def restore_backup(backup_abs: Path, target: Path) -> None:
    """Best-effort rollback after a failed write."""
    if backup_abs.exists():
        shutil.copy2(backup_abs, target)


class ProposeUIVariantsTool(BaseTool):
    """Propose 2-3 UI design variants so the user can preview and pick one."""

    name = "propose_ui_variants"
    description = (
        "Proposes 2-3 UI design variants (HTML/Tailwind) for a target file so the "
        "user can preview and compare them before applying."
    )
    args_schema = ProposeUIVariantsArgs
    # Only holds the proposal in memory for preview; nothing is written to disk.
    risk_level = RiskLevel.READ_ONLY

    def __init__(self, store: Optional[UIProposalStore] = None) -> None:
        self._store = store or get_ui_proposal_store()

    async def run(self, target_file_path: str, variants: List[UIVariant]) -> str:
        try:
            resolve_safe_target(target_file_path)
        except ValueError as exc:
            return f"Error: {exc}"
        self._store.save_proposal(
            target_file_path,
            [v.model_dump() for v in variants],
        )
        proposal = self._store.get_proposal() or {}
        return (
            f"Saved UI proposal {proposal.get('proposal_id', '')} with "
            f"{len(variants)} variants for '{target_file_path}'."
        )

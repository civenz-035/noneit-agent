"""Standalone proposal store, path guards, and file-apply helpers.

Self-contained (stdlib only) so the MCP server can run from any workspace,
independent of the personal-agent app.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional
from uuid import uuid4


class ProposalStore:
    """Stores the active UI proposal in a JSON file shared by server + preview."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = Lock()

    def _read(self) -> Optional[Dict[str, Any]]:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8") or "null")
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write(self, data: Optional[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def save_proposal(self, target_file_path: str, variants: List[Dict[str, Any]]) -> Dict[str, Any]:
        with self._lock:
            proposal = {
                "proposal_id": uuid4().hex,
                "target_file_path": target_file_path,
                "variants": [dict(v) for v in variants],
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._write(proposal)
            return dict(proposal)

    def get_proposal(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._read()

    def clear_proposal(self) -> None:
        with self._lock:
            self._write(None)


def resolve_safe_target(target_file_path: str, workspace_root: Path) -> Path:
    """Resolve target_file_path inside the workspace, raising ValueError on traversal."""
    if not target_file_path or not target_file_path.strip():
        raise ValueError("target_file_path is required")
    root = Path(workspace_root).resolve()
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


def ensure_not_protected(target: Path, prompts_dir: Path) -> None:
    """Raise PermissionError when target sits in the protected prompts dir."""
    protected = Path(prompts_dir).resolve()
    if target == protected or protected in target.parents:
        raise PermissionError(
            f"'{protected}' is write-protected: system prompt files cannot be "
            "overwritten by UI proposals"
        )


def create_backup(target: Path, workspace_root: Path) -> Optional[str]:
    """Copy an existing file into the timestamped backup dir; None when new."""
    if not target.exists():
        return None
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(workspace_root) / ".backups" / "ui-proposals"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"{target.name}.{timestamp}.bak"
    shutil.copy2(target, backup_path)
    return backup_path.relative_to(Path(workspace_root)).as_posix()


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


def apply_variant(
    store: ProposalStore,
    workspace_root: Path,
    prompts_dir: Path,
    variant_id: str,
    target_file_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply one variant of the active proposal; raises ValueError/PermissionError/OSError."""
    proposal = store.get_proposal()
    if proposal is None:
        raise LookupError("No active UI proposal")
    expected_target = proposal.get("target_file_path", "")
    if target_file_path and target_file_path != expected_target:
        raise ValueError(
            "target_file_path does not match the active proposal "
            f"('{expected_target}')"
        )
    target = resolve_safe_target(expected_target, workspace_root)
    ensure_not_protected(target, prompts_dir)
    variant = next(
        (v for v in proposal.get("variants", []) if v.get("id") == variant_id),
        None,
    )
    if variant is None:
        raise LookupError(f"Variant '{variant_id}' not found in the active proposal")

    backup_rel: Optional[str] = None
    backup_abs: Optional[Path] = None
    try:
        backup_rel = create_backup(target, workspace_root)
        if backup_rel:
            backup_abs = Path(workspace_root) / backup_rel
        apply_variant_content(target, variant["code_content"])
    except OSError:
        if backup_abs is not None:
            try:
                restore_backup(backup_abs, target)
            except OSError:
                pass
        raise

    store.clear_proposal()
    return {
        "status": "success",
        "message": "UI applied successfully",
        "backup_path": backup_rel,
        "target_file": expected_target,
        "variant_id": variant_id,
    }

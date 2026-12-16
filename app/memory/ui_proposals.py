"""In-memory storage for active UI design proposals awaiting user selection."""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any, Dict, List, Optional
from uuid import uuid4


class UIProposalStore:
    """Stores active UI proposals for preview."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._proposal: Optional[Dict[str, Any]] = None

    def save_proposal(self, target_file_path: str, variants: List[Dict[str, Any]]) -> None:
        with self._lock:
            self._proposal = {
                "proposal_id": uuid4().hex,
                "target_file_path": target_file_path,
                "variants": [dict(v) if isinstance(v, dict) else v for v in variants],
                "created_at": datetime.now(timezone.utc).isoformat(),
            }

    def get_proposal(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if self._proposal is None:
                return None
            return {
                **self._proposal,
                "variants": [dict(v) if isinstance(v, dict) else v for v in self._proposal["variants"]],
            }

    def clear_proposal(self) -> None:
        with self._lock:
            self._proposal = None


_default_store = UIProposalStore()


def get_ui_proposal_store() -> UIProposalStore:
    """Return the process-wide proposal store."""
    return _default_store


def reset_ui_proposal_store() -> None:
    """Clear the process-wide store (for tests)."""
    _default_store.clear_proposal()

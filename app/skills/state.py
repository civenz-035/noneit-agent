"""Persistent enabled/disabled state for skills (data/skills_state.json)."""
import json
import os
from pathlib import Path
from typing import Set

from app.config import get_settings


def skills_state_path() -> Path:
    """Resolve the state file lazily so env overrides apply in tests."""
    override = os.getenv("SKILLS_STATE_PATH")
    if override:
        return Path(override).resolve()
    return get_settings().skills_state_path


def load_state() -> dict:
    path = skills_state_path()
    if not path.exists():
        return {"disabled": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"disabled": []}
    if not isinstance(data, dict):
        return {"disabled": []}
    disabled = data.get("disabled")
    data["disabled"] = [str(i) for i in disabled] if isinstance(disabled, list) else []
    return data


def disabled_skill_ids() -> Set[str]:
    return {item.lower() for item in load_state().get("disabled", [])}


def set_skill_enabled(skill_id: str, enabled: bool) -> None:
    state = load_state()
    key = skill_id.lower()
    disabled = {item.lower() for item in state.get("disabled", [])}
    if enabled:
        disabled.discard(key)
    else:
        disabled.add(key)
    state["disabled"] = sorted(disabled)
    path = skills_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

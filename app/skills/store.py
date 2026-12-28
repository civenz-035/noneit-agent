"""Skills CRUD, import, toggle state, and path-safe file management."""
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

import yaml

from app.config import get_settings
from app.skills.loader import (
    SkillRegistry,
    _normalize_triggers,
    _split_frontmatter,
    parse_skill_file,
)
from app.skills.state import disabled_skill_ids, set_skill_enabled

SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
BUILTIN_SKILL_IDS = {"civil-calc", "code-review"}


def validate_skill_id(skill_id: str) -> str:
    value = (skill_id or "").strip()
    if not value or not SKILL_ID_RE.fullmatch(value):
        raise ValueError(
            "Invalid skill id: use lowercase letters, numbers, '-' or '_' (max 64)."
        )
    return value


def skills_root() -> Path:
    return get_settings().skills_dir.resolve()


def _safe_skill_dir(skill_id: str) -> Path:
    root = skills_root()
    target = root / skill_id
    if target.is_symlink():
        raise ValueError("Skill path may not be a symlink.")
    resolved = target.resolve()
    if resolved.parent != root:
        raise ValueError("Skill path escapes the skills directory.")
    return resolved


def _source_for(skill_id: str, path: Path, meta: Dict[str, Any]) -> str:
    raw = str(meta.get("source") or "").strip()
    if raw:
        return raw
    return "Built-in" if skill_id in BUILTIN_SKILL_IDS else "Custom"


def _updated_at(path: Path) -> str:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()


def _read_meta(path: Path) -> Dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    meta, _ = _split_frontmatter(raw)
    return meta


def _find_doc(skill_id: str):
    registry = SkillRegistry(skills_dir=skills_root())
    for doc in registry.discover(include_disabled=True):
        if doc.id == skill_id:
            return doc
    return None


def _item_from_doc(doc, disabled: set) -> Dict[str, Any]:
    path = Path(doc.path)
    meta = _read_meta(path)
    source = _source_for(doc.id, path, meta)
    keywords = list(doc.triggers)
    return {
        "id": doc.id,
        "name": doc.name,
        "description": doc.description,
        "keywords": keywords,
        "triggers": keywords,
        "enabled": doc.id not in disabled,
        "source": source,
        "command": f"/{doc.id}",
        "updated_at": _updated_at(path),
    }


def list_skill_details() -> List[Dict[str, Any]]:
    registry = SkillRegistry(skills_dir=skills_root())
    disabled = disabled_skill_ids()
    items = [_item_from_doc(doc, disabled) for doc in registry.discover(include_disabled=True)]
    items.sort(key=lambda item: item["id"])
    return items


def get_skill_detail(skill_id: str) -> Dict[str, Any]:
    value = validate_skill_id(skill_id)
    doc = _find_doc(value)
    if doc is None:
        raise KeyError(value)
    path = Path(doc.path)
    item = _item_from_doc(doc, disabled_skill_ids())
    raw_markdown = path.read_text(encoding="utf-8")
    item.update(
        {
            "body": doc.body,
            "instructions": doc.body,
            "raw_markdown": raw_markdown,
            "path": doc.path,
        }
    )
    return item


def _normalize_keywords(raw: Any) -> List[str]:
    if isinstance(raw, str):
        return _normalize_triggers(raw)
    return _normalize_triggers(raw)


def render_skill_markdown(data: Dict[str, Any]) -> str:
    frontmatter = {
        "name": data["name"],
        "description": data["description"],
        "keywords": data["keywords"],
        "source": data["source"],
    }
    header = yaml.safe_dump(
        frontmatter, allow_unicode=True, sort_keys=False, default_flow_style=False
    ).strip()
    body = (data.get("instructions") or "").strip()
    return f"---\n{header}\n---\n\n{body}\n"


def upsert_skill(skill_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    value = validate_skill_id(skill_id)
    target_dir = _safe_skill_dir(value)
    target_file = target_dir / "SKILL.md"
    existing_meta: Dict[str, Any] = {}
    if target_file.exists():
        existing_meta = _read_meta(target_file)

    raw_markdown = payload.get("raw_markdown")
    parsed_meta: Dict[str, Any] = {}
    parsed_body = ""
    if raw_markdown is not None:
        if not isinstance(raw_markdown, str) or not raw_markdown.strip():
            raise ValueError("raw_markdown must be a non-empty string.")
        parsed_meta, parsed_body = _split_frontmatter(raw_markdown)
        triggers_raw = parsed_meta.get("triggers")
        if triggers_raw is None:
            triggers_raw = parsed_meta.get("keywords")

    name = str(
        payload.get("name")
        or parsed_meta.get("name")
        or existing_meta.get("name")
        or value
    ).strip()
    description = str(
        payload.get("description")
        if payload.get("description") is not None
        else parsed_meta.get("description", existing_meta.get("description", ""))
    ).strip()
    if payload.get("keywords") is not None:
        keywords = _normalize_keywords(payload.get("keywords"))
    elif raw_markdown is not None:
        keywords = _normalize_keywords(
            parsed_meta.get("triggers", parsed_meta.get("keywords"))
        )
    else:
        keywords = _normalize_keywords(
            existing_meta.get("triggers", existing_meta.get("keywords"))
        )
    if payload.get("instructions") is not None:
        instructions = str(payload.get("instructions") or "").strip()
    elif raw_markdown is not None:
        instructions = parsed_body.strip()
    else:
        instructions = ""
    source = str(
        payload.get("source")
        or parsed_meta.get("source")
        or existing_meta.get("source")
        or ("Custom" if raw_markdown is not None or not target_file.exists() else _source_for(value, target_file, existing_meta))
    ).strip()
    if not description:
        description = f"Skill '{name}'"

    markdown = render_skill_markdown(
        {
            "name": name,
            "description": description,
            "keywords": keywords,
            "source": source,
            "instructions": instructions,
        }
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file.write_text(markdown, encoding="utf-8")
    if payload.get("enabled") is not None:
        set_skill_enabled(value, bool(payload.get("enabled")))
    return get_skill_detail(value)


def toggle_skill(skill_id: str, enabled: bool) -> Dict[str, Any]:
    value = validate_skill_id(skill_id)
    if _find_doc(value) is None:
        raise KeyError(value)
    set_skill_enabled(value, bool(enabled))
    return get_skill_detail(value)


def delete_skill(skill_id: str) -> Dict[str, Any]:
    value = validate_skill_id(skill_id)
    doc = _find_doc(value)
    if doc is None:
        raise KeyError(value)
    path = Path(doc.path)
    target_dir = _safe_skill_dir(value)
    path.unlink(missing_ok=True)
    try:
        if target_dir.exists() and not any(target_dir.iterdir()):
            target_dir.rmdir()
    except OSError:
        pass
    set_skill_enabled(value, True)
    return {"deleted": value}

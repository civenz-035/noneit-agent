"""Custom slash commands: CRUD, storage, and auto-detect import."""
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.config import get_settings
from app.skills.loader import _split_frontmatter

COMMAND_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
IMPORT_TYPE_SKILL = "skill"
IMPORT_TYPE_COMMAND = "command"
PATH_TRAVERSAL_RE = re.compile(r"(?:\.\.|\0|[/\\])")


class CustomCommand(BaseModel):
    """Markdown-backed custom slash command stored under data/commands/."""

    name: str = Field(..., description="Unique command slug (a-z, 0-9, -, _)")
    description: str = Field(default="", description="Short description for help")
    prompt_template: str = Field(..., description="Prompt template with $ARGUMENTS")
    path: str = Field(default="", description="Resolved file path")
    aliases: List[str] = Field(default_factory=list)
    created_at: str = Field(default="")
    updated_at: str = Field(default="")


class ImportPreview(BaseModel):
    """Preview of an imported file before committing."""

    detected_type: str = Field(..., description="skill or command")
    name: str
    description: str
    content: str
    aliases: List[str] = Field(default_factory=list)
    source_path: str = Field(default="")
    warnings: List[str] = Field(default_factory=list)


def _validate_command_id(name: str) -> str:
    value = (name or "").strip()
    # Reject path traversal and invalid characters before normalizing
    if PATH_TRAVERSAL_RE.search(value):
        raise ValueError("Command name must not contain path traversal characters.")
    # Normalize after security checks
    value = value.lower()
    if not value or not COMMAND_ID_RE.fullmatch(value):
        raise ValueError(
            "Invalid command name: use lowercase letters, numbers, '-' or '_' (max 64)."
        )
    return value


def _commands_dir() -> Path:
    return get_settings().commands_dir.resolve()


def _command_path(name: str) -> Path:
    root = _commands_dir()
    target = root / f"{name}.md"
    if target.is_symlink():
        raise ValueError("Command path may not be a symlink.")
    resolved = target.resolve()
    if resolved.parent != root:
        raise ValueError("Command path escapes the commands directory.")
    return resolved


def list_custom_commands() -> List[Dict[str, Any]]:
    """List all custom slash commands with metadata."""
    root = _commands_dir()
    if not root.is_dir():
        return []
    items: List[Dict[str, Any]] = []
    for path in sorted(root.glob("*.md")):
        try:
            cmd = load_custom_command(path.stem)
            if cmd:
                items.append(
                    {
                        "name": cmd.name,
                        "description": cmd.description,
                        "prompt_template": cmd.prompt_template,
                        "path": cmd.path,
                        "aliases": cmd.aliases,
                        "created_at": cmd.created_at,
                        "updated_at": cmd.updated_at,
                        "type": "custom_command",
                    }
                )
        except Exception:
            continue
    return items


def load_custom_command(name: str) -> Optional[CustomCommand]:
    """Load a custom command by name."""
    try:
        valid_name = _validate_command_id(name)
    except ValueError:
        return None
    path = _command_path(valid_name)
    if not path.is_file():
        return None
    raw = path.read_text(encoding="utf-8")
    meta, body = _split_frontmatter(raw)
    cmd_name = str(meta.get("name") or valid_name).strip()
    description = str(meta.get("description") or "").strip()
    if not description:
        first_line = next(
            (ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), ""
        )
        description = first_line or f"Run /{cmd_name}"
    raw_aliases = meta.get("aliases") or []
    aliases = (
        [str(a).strip().lower() for a in raw_aliases if str(a).strip()]
        if isinstance(raw_aliases, list)
        else []
    )
    created = str(meta.get("created_at") or "").strip()
    updated = str(meta.get("updated_at") or "").strip()
    return CustomCommand(
        name=cmd_name,
        description=description,
        prompt_template=body.strip(),
        path=str(path),
        aliases=aliases,
        created_at=created,
        updated_at=updated,
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _render_command_markdown(
    name: str,
    description: str,
    prompt_template: str,
    aliases: List[str],
    created_at: str,
    updated_at: str,
) -> str:
    frontmatter: Dict[str, Any] = {
        "name": name,
        "description": description,
        "type": "custom_command",
    }
    if aliases:
        frontmatter["aliases"] = aliases
    if created_at:
        frontmatter["created_at"] = created_at
    if updated_at:
        frontmatter["updated_at"] = updated_at
    import yaml

    header = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{header}\n---\n\n{prompt_template.strip()}\n"


def upsert_custom_command(
    name: str,
    description: str,
    prompt_template: str,
    aliases: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Create or update a custom slash command."""
    valid_name = _validate_command_id(name)
    path = _command_path(valid_name)
    existing: Optional[CustomCommand] = None
    if path.is_file():
        existing = load_custom_command(valid_name)
    created_at = existing.created_at if existing else _now_iso()
    updated_at = _now_iso()
    final_aliases = aliases or []
    markdown = _render_command_markdown(
        valid_name,
        description,
        prompt_template,
        final_aliases,
        created_at,
        updated_at,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    cmd = load_custom_command(valid_name)
    if not cmd:
        raise RuntimeError(f"Failed to load command after upsert: {valid_name}")
    return {
        "name": cmd.name,
        "description": cmd.description,
        "prompt_template": cmd.prompt_template,
        "path": cmd.path,
        "aliases": cmd.aliases,
        "created_at": cmd.created_at,
        "updated_at": cmd.updated_at,
        "type": "custom_command",
    }


def delete_custom_command(name: str) -> Dict[str, Any]:
    """Delete a custom slash command by name."""
    valid_name = _validate_command_id(name)
    path = _command_path(valid_name)
    if not path.is_file():
        raise KeyError(f"Command '{valid_name}' not found")
    path.unlink()
    return {"deleted": valid_name}


def detect_import_type(filename: str, content: str) -> Tuple[str, Dict[str, Any]]:
    """Auto-detect whether content is a Skill or a Custom Command.

    Returns (type, parsed_data) where type is 'skill' or 'command'.
    """
    lower_name = filename.lower()
    meta, body = _split_frontmatter(content)
    is_skill_file = (
        lower_name == "skill.md"
        or "skill" in str(meta.get("type", "")).lower()
    )
    has_skill_frontmatter = bool(meta.get("keywords") or meta.get("triggers"))

    if is_skill_file or has_skill_frontmatter:
        name = str(meta.get("name") or Path(filename).stem).strip()
        description = str(meta.get("description") or "").strip()
        keywords_raw = meta.get("triggers") or meta.get("keywords") or []
        if isinstance(keywords_raw, str):
            keywords = [k.strip() for k in keywords_raw.split(",") if k.strip()]
        else:
            keywords = [str(k).strip() for k in keywords_raw if str(k).strip()]
        return IMPORT_TYPE_SKILL, {
            "name": name,
            "description": description,
            "keywords": keywords,
            "instructions": body.strip(),
            "raw_markdown": content,
        }

    name = str(meta.get("name") or Path(filename).stem).strip()
    description = str(meta.get("description") or "").strip()
    aliases_raw = meta.get("aliases") or []
    aliases = (
        [str(a).strip().lower() for a in aliases_raw if str(a).strip()]
        if isinstance(aliases_raw, list)
        else []
    )
    return IMPORT_TYPE_COMMAND, {
        "name": name,
        "description": description,
        "prompt_template": body.strip(),
        "aliases": aliases,
    }


def preview_import(filename: str, content: str) -> ImportPreview:
    """Preview an import without committing."""
    detected_type, data = detect_import_type(filename, content)
    warnings: List[str] = []
    name = data.get("name") or Path(filename).stem
    try:
        _validate_command_id(name)
    except ValueError:
        warnings.append(f"Name '{name}' will be sanitized to match required pattern.")
        name = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")[:64] or "imported"
    return ImportPreview(
        detected_type=detected_type,
        name=name,
        description=data.get("description") or "",
        content=data.get("instructions") or data.get("prompt_template") or "",
        aliases=data.get("aliases") or data.get("keywords") or [],
        source_path=filename,
        warnings=warnings,
    )


def execute_import(
    filename: str, content: str, force_type: Optional[str] = None
) -> Dict[str, Any]:
    """Import a file as either a Skill or Custom Command.

    If force_type is provided ('skill' or 'command'), uses that.
    Otherwise auto-detects from content and filename.
    """
    import_type = (force_type or "").strip().lower()
    if import_type and import_type not in (IMPORT_TYPE_SKILL, IMPORT_TYPE_COMMAND):
        raise ValueError(f"Invalid force_type: {force_type}")
    # Reject path traversal in filename early
    safe_filename = Path(filename).name
    if PATH_TRAVERSAL_RE.search(filename) or safe_filename != filename:
        raise ValueError("Filename must not contain path traversal characters.")
    detected_type, data = detect_import_type(filename, content)
    final_type = import_type or detected_type
    name = data.get("name") or Path(filename).stem
    try:
        name = _validate_command_id(name)
    except ValueError:
        name = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")[:64] or "imported"
        name = _validate_command_id(name)

    if final_type == IMPORT_TYPE_SKILL:
        from app.skills import store as skill_store

        payload = {
            "name": data.get("name") or name,
            "description": data.get("description") or "",
            "keywords": data.get("keywords") or [],
            "instructions": data.get("instructions") or data.get("raw_markdown") or "",
            "raw_markdown": content,
            "source": "Imported",
        }
        detail = skill_store.upsert_skill(name, payload)
        detail["import_type"] = IMPORT_TYPE_SKILL
        return detail

    return {
        "name": name,
        "description": data.get("description") or "",
        "prompt_template": data.get("prompt_template") or "",
        "aliases": data.get("aliases") or [],
        "import_type": IMPORT_TYPE_COMMAND,
        **upsert_custom_command(
            name,
            data.get("description") or "",
            data.get("prompt_template") or data.get("instructions") or "",
            data.get("aliases") or [],
        ),
    }

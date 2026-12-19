"""Builtin precise partial-edit tool for existing workspace files."""
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from app.security.policy import RiskLevel
from app.tools.base import BaseTool


class EditFileArgs(BaseModel):
    path: str = Field(
        ...,
        description="Relative path to the existing file inside the workspace.",
    )
    old_string: str = Field(
        ...,
        min_length=1,
        description="Exact text to find in the file. Must match uniquely unless replace_all=true.",
    )
    new_string: str = Field(
        default="",
        description="Replacement text for old_string.",
    )
    replace_all: bool = Field(
        default=False,
        description="Replace every occurrence of old_string instead of requiring a unique match.",
    )


class EditFileTool(BaseTool):
    """Replace exact text in an existing file within a configured workspace root."""

    name = "edit_file"
    description = (
        "Edit part of an existing text file by replacing an exact old_string with new_string. "
        "Prefer this over write_file for changing part of an existing file. "
        "Requires approval because it modifies the filesystem."
    )
    args_schema = EditFileArgs
    risk_level = RiskLevel.WRITE

    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        protected_dirs: Optional[List[Path]] = None,
    ) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.protected_dirs = [
            Path(directory).resolve() for directory in (protected_dirs or [])
        ]

    def _resolve_safe_path(self, rel_path: str) -> Path:
        candidate = (self.workspace_root / rel_path).resolve()
        try:
            candidate.relative_to(self.workspace_root)
        except ValueError as exc:
            raise PermissionError(
                f"Access denied: '{rel_path}' is outside workspace root"
            ) from exc
        for protected in self.protected_dirs:
            if candidate == protected or protected in candidate.parents:
                raise PermissionError(
                    f"'{rel_path}' is protected: system prompt files can only be "
                    "edited from Settings > Prompt (SOUL.md / AGENTS.md)"
                )
        return candidate

    async def run(
        self,
        path: str,
        old_string: str,
        new_string: str = "",
        replace_all: bool = False,
    ) -> str:
        try:
            target = self._resolve_safe_path(path)
        except PermissionError as exc:
            return f"Error: {exc}"

        if not target.exists():
            return f"Error: file not found: '{path}'"
        if not target.is_file():
            return f"Error: '{path}' is not a regular file"
        if not old_string:
            return "Error: old_string must not be empty"

        try:
            original = target.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return f"Error: '{path}' is not a valid UTF-8 text file"

        uses_crlf = "\r\n" in original
        content = original.replace("\r\n", "\n")
        needle = old_string.replace("\r\n", "\n")
        replacement = new_string.replace("\r\n", "\n")

        count = content.count(needle)
        if count == 0:
            return (
                f"Error: old_string not found in '{path}'. "
                "Read the file again and copy the exact text."
            )
        if count > 1 and not replace_all:
            return (
                f"Error: old_string matches {count} places in '{path}'. "
                "Include more surrounding text to make it unique, or pass replace_all=true."
            )

        if replace_all:
            updated = content.replace(needle, replacement)
            replaced = count
        else:
            updated = content.replace(needle, replacement, 1)
            replaced = 1

        if uses_crlf:
            updated = updated.replace("\n", "\r\n")
        target.write_bytes(updated.encode("utf-8"))
        return f"Replaced {replaced} occurrence(s) in '{path}'."

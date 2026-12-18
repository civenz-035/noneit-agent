"""Builtin tool for pushing a workspace HTML file or local URL to the Web UI Preview panel."""
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.api.routes.workspace_preview import set_preview_override
from app.config import get_settings
from app.security.policy import RiskLevel
from app.tools.base import BaseTool


class OpenPreviewArgs(BaseModel):
    """Arguments for opening a file or URL in the Web UI Preview panel."""

    target: str = Field(
        ...,
        min_length=1,
        description=(
            "Workspace-relative file path (e.g. 'header-preview.html', 'web/index.html') "
            "or an http(s):// URL (e.g. 'http://127.0.0.1:3000') to display in the Preview panel."
        ),
    )
    title: Optional[str] = Field(
        default=None,
        description="Optional short display title shown in the Preview bar.",
    )


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


class OpenPreviewTool(BaseTool):
    """Push a workspace HTML file or running web app URL into the Web UI Preview panel."""

    name = "open_preview"
    description = (
        "Opens a workspace HTML/web file (e.g. 'header-preview.html', 'dist/index.html') "
        "or a local http(s):// server URL directly in the Web UI Preview panel. "
        "Use this whenever the user asks to preview, show, or open a page/file in Preview. "
        "Never tell the user to run 'open', 'start', or 'xdg-open' in a terminal."
    )
    args_schema = OpenPreviewArgs
    risk_level = RiskLevel.READ_ONLY

    def __init__(self, workspace_root: Optional[Path] = None) -> None:
        self._workspace_root = workspace_root

    async def run(self, target: str, title: Optional[str] = None) -> str:
        raw = target.strip()
        if not raw:
            return "Error: target is required."

        root = (
            self._workspace_root
            if self._workspace_root is not None
            else get_settings().workspace_root
        ).resolve()
        root_str = str(root)

        if _is_http_url(raw):
            display = (title or "").strip() or urlparse(raw).netloc
            entry = set_preview_override(root_str, name=display, url=raw, source="agent")
            return (
                f"Opened '{entry['name']}' in the Web UI Preview panel ({entry['url']}). "
                "The user can view it directly in the Preview tab."
            )

        if "://" in raw:
            return "Error: only http:// and https:// URLs or workspace-relative file paths are supported."

        if Path(raw).is_absolute():
            return "Error: target file path must be relative to the workspace root."

        candidate = (root / raw).resolve()
        try:
            rel = candidate.relative_to(root).as_posix()
        except ValueError:
            return f"Error: '{raw}' is outside the workspace root."

        if not candidate.is_file():
            return f"Error: file '{rel}' does not exist in the workspace."

        display = (title or "").strip() or candidate.name
        url = f"/api/agent/workspace/preview-static/{rel}"
        entry = set_preview_override(
            root_str, name=display, url=url, path=rel, source="agent"
        )
        return (
            f"Opened '{entry['name']}' ({rel}) in the Web UI Preview panel. "
            "The user can view it directly in the Preview tab."
        )

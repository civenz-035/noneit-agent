"""Builtin sandboxed shell command execution tool (requires HITL approval)."""
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel, Field

from app.security.policy import RiskLevel
from app.tools.base import BaseTool
from app.workspace.local_backend import LocalWorkspaceBackend
from app.workspace.protocol import DEFAULT_SHELL_TIMEOUT, WorkspaceBackend

DEFAULT_MAX_OUTPUT_CHARS = 8000


class RunCommandArgs(BaseModel):
    command: str = Field(
        ...,
        description="Shell command to execute inside the workspace (e.g. 'git status', 'python -m pytest').",
    )
    cwd: str = Field(
        default=".",
        description="Relative working directory inside workspace_root (default: '.').",
    )
    timeout_sec: int = Field(
        default=DEFAULT_SHELL_TIMEOUT,
        ge=1,
        le=120,
        description="Timeout in seconds before terminating the command.",
    )


class RunCommandTool(BaseTool):
    """Execute a shell command inside the workspace with timeout and output capping."""

    name = "run_command"
    description = (
        "Execute a terminal/shell command inside the workspace (e.g. git, python, pytest, ssh). "
        "Classified as DANGEROUS and requires human approval before execution."
    )
    args_schema = RunCommandArgs
    risk_level = RiskLevel.DANGEROUS

    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        max_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
        protected_dirs: Optional[List[Path]] = None,
        workspace_backend: Optional[WorkspaceBackend] = None,
    ) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.max_chars = max_chars
        self.protected_dirs = [
            Path(directory).resolve() for directory in (protected_dirs or [])
        ]
        self.backend: WorkspaceBackend = workspace_backend or LocalWorkspaceBackend(
            self.workspace_root, protected_dirs=self.protected_dirs
        )

    def _touches_protected(self, command: str) -> bool:
        """Best-effort guard: refuse commands that name a protected directory."""
        lowered = command.lower().replace("\\", "/")
        for directory in self.protected_dirs:
            hints = {str(directory).lower().replace("\\", "/")}
            try:
                hints.add(
                    str(directory.relative_to(self.workspace_root))
                    .lower()
                    .replace("\\", "/")
                )
            except ValueError:
                pass
            if any(hint and hint in lowered for hint in hints):
                return True
        return False

    async def run(
        self,
        command: str,
        cwd: str = ".",
        timeout_sec: int = DEFAULT_SHELL_TIMEOUT,
    ) -> str:
        if self._touches_protected(command):
            return (
                "Error: command targets a protected directory. System prompt files "
                "can only be edited from Settings > Prompt (SOUL.md / AGENTS.md)."
            )
        try:
            result = await self.backend.run_command(
                command, cwd=cwd, timeout_sec=timeout_sec
            )
        except PermissionError as exc:
            return f"Error: {exc}"
        except FileNotFoundError:
            return f"Error: working directory not found: '{cwd}'"
        except TimeoutError:
            return f"Error: command timed out after {timeout_sec}s: {command}"

        parts = [
            f"Workspace: {self.backend.display_uri}",
            f"exit_code: {result.exit_code}",
        ]
        if result.stdout:
            parts.append(f"stdout:\n{result.stdout}")
        if result.stderr:
            parts.append(f"stderr:\n{result.stderr}")
        output = "\n".join(parts)

        if len(output) > self.max_chars:
            output = (
                output[: self.max_chars]
                + f"\n... [truncated at {self.max_chars} chars]"
            )
        return output

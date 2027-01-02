"""Builtin tools package and default registry factory."""
from pathlib import Path
from typing import Optional
from app.config import get_settings
from app.memory.long_term import SQLiteMemoryStore
from app.skills.loader import SkillRegistry

from app.tools.builtin.calculator import CalculatorTool
from app.tools.builtin.edit_tool import EditFileTool
from app.tools.builtin.file_tools import (
    ListDirTool,
    ReadFileTool,
    SearchTextTool,
    WriteFileTool,
)
from app.tools.builtin.memory_tools import SaveMemoryTool, SearchMemoryTool
from app.tools.builtin.plan_tool import UpdatePlanTool
from app.tools.builtin.preview_tool import OpenPreviewTool
from app.tools.builtin.remote_tools import (
    RemoteExecTool,
    RemoteListDirTool,
    RemoteNodesTool,
    RemoteReadFileTool,
    resolve_ssot_dir,
)
from app.tools.builtin.shell_tool import RunCommandTool
from app.tools.builtin.skill_tools import LoadSkillTool
from app.tools.builtin.time_tool import GetCurrentTimeTool
from app.tools.builtin.ui_proposals import ProposeUIVariantsTool
from app.tools.builtin.web_tools import FetchPageTool, WebSearchTool
from app.tools.registry import ToolRegistry
from app.workspace.protocol import WorkspaceBackend


def create_default_registry(
    workspace_root: Optional[Path] = None,
    memory_store: Optional[SQLiteMemoryStore] = None,
    session_id: Optional[str] = None,
    skill_registry: Optional[SkillRegistry] = None,
    ssot_dir: Optional[Path] = None,
    workspace_backend: Optional[WorkspaceBackend] = None,
) -> ToolRegistry:
    """Create a ToolRegistry pre-populated with general-purpose builtin tools."""
    from app.core.prompt_files import PromptFiles

    registry = ToolRegistry()
    registry.register(GetCurrentTimeTool())
    registry.register(CalculatorTool())
    root = Path(workspace_root).resolve() if workspace_root else get_settings().workspace_root

    # Protect: prompts_dir, repo_root/AGENTS.md, and repo_root/.git
    protected = [get_settings().prompts_dir]
    # Resolve the application repo root dynamically (no hardcoded paths)
    # __file__ is app/tools/builtin/__init__.py -> 3 parents up = repo root
    repo_root = Path(__file__).resolve().parents[3]
    protected.append(repo_root / "AGENTS.md")  # Contributor rules file
    protected.append(repo_root / ".git")  # Git metadata
    registry.register(
        ReadFileTool(workspace_root=root, workspace_backend=workspace_backend)
    )
    registry.register(
        WriteFileTool(
            workspace_root=root,
            protected_dirs=protected,
            workspace_backend=workspace_backend,
        )
    )
    registry.register(
        EditFileTool(
            workspace_root=root,
            protected_dirs=protected,
            workspace_backend=workspace_backend,
        )
    )
    registry.register(
        ListDirTool(workspace_root=root, workspace_backend=workspace_backend)
    )
    registry.register(
        SearchTextTool(workspace_root=root, workspace_backend=workspace_backend)
    )
    registry.register(
        RunCommandTool(
            workspace_root=root,
            protected_dirs=protected,
            workspace_backend=workspace_backend,
        )
    )
    store = memory_store or SQLiteMemoryStore()
    registry.register(SaveMemoryTool(memory_store=store, session_id=session_id))
    registry.register(SearchMemoryTool(memory_store=store))
    registry.register(UpdatePlanTool())
    registry.register(LoadSkillTool(skill_registry=skill_registry or SkillRegistry()))
    registry.register(WebSearchTool())
    registry.register(FetchPageTool())
    registry.register(ProposeUIVariantsTool())
    registry.register(
        OpenPreviewTool(workspace_root=root, workspace_backend=workspace_backend)
    )
    resolved_ssot = resolve_ssot_dir(ssot_dir)
    if (resolved_ssot / "bootstrap" / "nodes").is_dir():
        registry.register(RemoteNodesTool(ssot_dir=resolved_ssot))
        registry.register(RemoteListDirTool(ssot_dir=resolved_ssot))
        registry.register(RemoteReadFileTool(ssot_dir=resolved_ssot))
        registry.register(RemoteExecTool(ssot_dir=resolved_ssot))
    return registry


__all__ = [
    "CalculatorTool",
    "EditFileTool",
    "GetCurrentTimeTool",
    "ListDirTool",
    "LoadSkillTool",
    "OpenPreviewTool",
    "ProposeUIVariantsTool",
    "ReadFileTool",
    "RemoteExecTool",
    "RemoteListDirTool",
    "RemoteNodesTool",
    "RemoteReadFileTool",
    "RunCommandTool",
    "SaveMemoryTool",
    "SearchMemoryTool",
    "SearchTextTool",
    "UpdatePlanTool",
    "WebSearchTool",
    "FetchPageTool",
    "WriteFileTool",
    "create_default_registry",
]

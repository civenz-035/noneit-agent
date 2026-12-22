"""Phase 1 Agent Readiness tests: AGENTS.md protection and handoff filename consistency.

These tests verify the guards that protect the contributor AGENTS.md from
accidental overwrite and ensure consistent handoff filename references.
"""
from pathlib import Path
from unittest.mock import patch

import pytest

from app.commands.registry import DEFAULT_COMMANDS
from app.core.prompt_files import PromptFiles
from app.workspace.security import resolve_local_path


class TestPromptFilesRepoRootGuard:
    """Verify PromptFiles.write() refuses to overwrite repo root files."""

    def test_write_raises_when_prompts_dir_is_repo_root(self, tmp_path: Path) -> None:
        """PromptFiles.write() must raise ValueError if prompts_dir == repo root."""
        # Simulate repo root by pointing prompts_dir to the app's actual repo root
        repo_root = Path(__file__).resolve().parent.parent

        pf = PromptFiles(directory=repo_root)

        with pytest.raises(ValueError) as exc_info:
            pf.write("AGENTS.md", "# Test content\n")

        assert "Refusing to write prompt files to repository root" in str(exc_info.value)

    def test_write_succeeds_in_normal_prompts_dir(self, tmp_path: Path) -> None:
        """PromptFiles.write() should succeed when prompts_dir is not repo root."""
        prompts_dir = tmp_path / "prompts"
        pf = PromptFiles(directory=prompts_dir)

        result = pf.write("AGENTS.md", "# Test content\n")

        assert result["name"] == "AGENTS.md"
        assert result["chars"] > 0
        assert (prompts_dir / "AGENTS.md").exists()


class TestWorkspaceSecurityProtectedPaths:
    """Verify workspace security handles protected file paths correctly."""

    def test_resolve_inside_workspace_succeeds(self, tmp_path: Path) -> None:
        """resolve_local_path succeeds for paths inside workspace."""
        root = tmp_path / "workspace"
        root.mkdir()
        (root / "subdir").mkdir()
        (root / "subdir" / "file.txt").write_text("test")

        # Path inside workspace should resolve
        result = resolve_local_path(
            root=root,
            user_path="subdir/file.txt",
            protected_dirs=None,
        )
        assert result.name == "file.txt"

    def test_resolve_outside_workspace_blocked(self, tmp_path: Path) -> None:
        """resolve_local_path blocks paths outside workspace root."""
        root = tmp_path / "workspace"
        root.mkdir()
        outside_file = tmp_path / "outside.txt"
        outside_file.write_text("test")

        with pytest.raises(PermissionError) as exc_info:
            resolve_local_path(
                root=root,
                user_path="../outside.txt",
                protected_dirs=None,
            )

        assert "outside workspace root" in str(exc_info.value).lower()


class TestHandoffFilenameConsistency:
    """Verify handoff command references use correct filename."""

    def test_default_commands_use_hyphenated_filename(self) -> None:
        """DEFAULT_COMMANDS['handoffs.md'] must reference session-joint.md not session_joint.md."""
        handoff_body = DEFAULT_COMMANDS.get("handoffs.md", "")

        # Must use hyphenated form
        assert "session-joint.md" in handoff_body, (
            "handoffs.md command should reference 'session-joint.md'"
        )
        # Must NOT use underscore form
        assert "session_joint.md" not in handoff_body, (
            "handoffs.md command should NOT reference 'session_joint.md'"
        )

    def test_handoffs_md_template_uses_correct_filename(self) -> None:
        """data/commands/handoffs.md must reference session-joint.md."""
        handoffs_path = Path(__file__).parent.parent / "data" / "commands" / "handoffs.md"

        if handoffs_path.exists():
            content = handoffs_path.read_text(encoding="utf-8")
            assert "session-joint.md" in content, (
                "data/commands/handoffs.md should reference 'session-joint.md'"
            )
            assert "session_joint.md" not in content, (
                "data/commands/handoffs.md should NOT reference 'session_joint.md'"
            )


class TestRepoRootProtectedInDefaultRegistry:
    """Verify create_default_registry adds repo root AGENTS.md and .git to protected."""

    def test_default_registry_includes_repo_root_agents_md(self) -> None:
        """create_default_registry must protect repo_root/AGENTS.md."""
        from app.tools.builtin import create_default_registry

        registry = create_default_registry()

        # Find WriteFileTool and check its protected_dirs
        write_tool = registry.get("write_file")
        assert write_tool is not None, "write_file tool must be registered"

        protected = getattr(write_tool, "protected_dirs", [])
        repo_root = Path(__file__).resolve().parent.parent

        # Check that repo_root/AGENTS.md is in protected
        protected_strs = [str(p) for p in protected]
        agents_md = str((repo_root / "AGENTS.md").resolve())
        assert agents_md in protected_strs, (
            f"repo_root/AGENTS.md ({agents_md}) must be in protected_dirs. "
            f"Got: {protected_strs}"
        )

    def test_default_registry_includes_repo_root_git(self) -> None:
        """create_default_registry must protect repo_root/.git."""
        from app.tools.builtin import create_default_registry

        registry = create_default_registry()

        run_tool = registry.get("run_command")
        assert run_tool is not None, "run_command tool must be registered"

        protected = getattr(run_tool, "protected_dirs", [])
        repo_root = Path(__file__).resolve().parent.parent

        protected_strs = [str(p) for p in protected]
        git_dir = str((repo_root / ".git").resolve())
        assert git_dir in protected_strs, (
            f"repo_root/.git ({git_dir}) must be in protected_dirs. Got: {protected_strs}"
        )

    def test_default_registry_includes_prompts_dir(self) -> None:
        """create_default_registry must include prompts_dir in protected list."""
        from app.tools.builtin import create_default_registry
        from app.config import get_settings

        registry = create_default_registry()
        write_tool = registry.get("write_file")

        protected = getattr(write_tool, "protected_dirs", [])
        prompts_dir = str(get_settings().prompts_dir)

        protected_strs = [str(p) for p in protected]
        assert prompts_dir in protected_strs, (
            f"prompts_dir ({prompts_dir}) must be in protected_dirs"
        )

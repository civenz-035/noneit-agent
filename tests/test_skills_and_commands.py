"""Tests for skills <-> slash commands wiring and custom commands registry."""
from pathlib import Path

import pytest

from app.commands.custom_commands import (
    delete_custom_command,
    execute_import,
    list_custom_commands,
    preview_import,
    upsert_custom_command,
)
from app.commands.registry import CommandRegistry


# --------------------------------------------------------------------- fixtures
@pytest.fixture
def skills_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Temporary skills and commands directories with env overrides."""
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    commands_dir = tmp_path / "commands"
    commands_dir.mkdir(parents=True, exist_ok=True)
    state_path = tmp_path / "skills_state.json"
    state_path.write_text("{}", encoding="utf-8")

    monkeypatch.setenv("SKILLS_DIR", str(skills_dir))
    monkeypatch.setenv("COMMANDS_DIR", str(commands_dir))
    monkeypatch.setenv("SKILLS_STATE_PATH", str(state_path))

    from app.config import get_settings

    get_settings.cache_clear()
    yield {
        "skills_dir": skills_dir,
        "commands_dir": commands_dir,
        "state_path": state_path,
    }
    get_settings.cache_clear()


@pytest.fixture
def client(skills_env):
    """FastAPI test client with skills and commands fixtures."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


# -------------------------------------------------- Skills <-> Slash Commands
def _write_skill(skills_dir: Path, skill_id: str, content: str) -> Path:
    skill_folder = skills_dir / skill_id
    skill_folder.mkdir(parents=True, exist_ok=True)
    skill_file = skill_folder / "SKILL.md"
    skill_file.write_text(content, encoding="utf-8")
    return skill_file


def test_skill_appears_in_commands_list(skills_env, client):
    """Newly created skill must appear in /api/commands immediately."""
    _write_skill(
        skills_env["skills_dir"],
        "beam-check",
        "---\n"
        "name: Beam Check\n"
        "description: Check beam design\n"
        "keywords:\n  - beam\n  - check\n"
        "---\n"
        "Run beam validation steps.\n",
    )

    resp = client.get("/api/commands")
    assert resp.status_code == 200
    data = resp.json()
    skill_names = [s["name"] for s in data.get("skills", [])]
    assert "beam-check" in skill_names


def test_skill_slash_dispatch_returns_expanded_prompt(skills_env):
    """Dispatching /<skill_name> returns expanded skill instructions."""
    _write_skill(
        skills_env["skills_dir"],
        "steel-design",
        "---\n"
        "name: Steel Design\n"
        "description: Design steel members\n"
        "---\n"
        "Perform steel member design per AISC.\n",
    )

    from app.config import get_settings

    get_settings.cache_clear()
    registry = CommandRegistry(commands_dir=skills_env["commands_dir"])

    import asyncio

    result = asyncio.run(
        registry.dispatch(
            "/steel-design column section W12x26",
            session_id="test-session",
            channel_name="chat",
        )
    )
    assert result is not None
    assert result.handled is False
    assert result.expanded_prompt is not None
    assert "Steel Design" in result.expanded_prompt
    assert "column section W12x26" in result.expanded_prompt


# --------------------------------------------------- Custom Commands CRUD
def test_custom_command_crud_roundtrip(skills_env):
    """Create, list, and delete custom slash commands."""
    cmd = upsert_custom_command(
        name="git-push",
        description="Push changes to origin",
        prompt_template="Run `git push` with the following context: $ARGUMENTS",
        aliases=["push"],
    )
    assert cmd["name"] == "git-push"
    assert cmd["description"] == "Push changes to origin"
    assert "git push" in cmd["prompt_template"]

    items = list_custom_commands()
    names = [item["name"] for item in items]
    assert "git-push" in names

    deleted = delete_custom_command("git-push")
    assert deleted["deleted"] == "git-push"

    items = list_custom_commands()
    assert "git-push" not in [item["name"] for item in items]


def test_custom_command_invalid_slug_rejected(skills_env):
    """Path traversal or invalid slugs must raise ValueError."""
    with pytest.raises(ValueError):
        upsert_custom_command(
            name="../etc/passwd", description="x", prompt_template="x"
        )
    with pytest.raises(ValueError):
        upsert_custom_command(
            name="has spaces", description="x", prompt_template="x"
        )
    # Note: "UPPERCASE" normalizes to "uppercase" which is valid
    # and is accepted after lowercasing


def test_custom_command_appears_in_api(client, skills_env):
    """Custom commands created via API appear in listing."""
    resp = client.post(
        "/api/commands/custom",
        json={
            "name": "hello-world",
            "description": "Say hello",
            "prompt_template": "Say hello to $ARGUMENTS",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["saved"] is True
    assert data["command"]["name"] == "hello-world"

    list_resp = client.get("/api/commands/custom")
    assert list_resp.status_code == 200
    names = [c["name"] for c in list_resp.json().get("commands", [])]
    assert "hello-world" in names


# ------------------------------------------------------- Auto-Detect Import
def test_import_preview_detects_skill_vs_command(skills_env):
    """Preview should correctly detect skill vs command based on content."""
    skill_preview = preview_import(
        "SKILL.md",
        "---\nname: test-skill\nkeywords:\n  - test\n---\nDo something.\n",
    )
    assert skill_preview.detected_type == "skill"

    cmd_preview = preview_import(
        "my-command.md",
        "---\nname: my-command\ndescription: Test command\n---\nDo something else.\n",
    )
    assert cmd_preview.detected_type == "command"


def test_execute_import_creates_skill(skills_env):
    """Importing skill content creates a skill folder and file."""
    result = execute_import(
        "new-skill.md",
        "---\nname: new-skill\nkeywords:\n  - demo\n---\nDemo skill body.\n",
        force_type="skill",
    )
    assert result.get("import_type") == "skill"
    assert result.get("id") == "new-skill" or result.get("name") == "new-skill"

    # Verify skill file exists
    skill_file = skills_env["skills_dir"] / "new-skill" / "SKILL.md"
    assert skill_file.is_file()


def test_execute_import_creates_custom_command(skills_env):
    """Importing non-skill content creates a custom command."""
    result = execute_import(
        "status-check.md",
        "---\n"
        "name: status-check\n"
        "description: Check status\n"
        "---\n"
        "Run system status check.\n",
        force_type="command",
    )
    assert result.get("import_type") == "command"
    assert result["name"] == "status-check"

    items = list_custom_commands()
    assert "status-check" in [c["name"] for c in items]


# --------------------------------------------------- Path Traversal Security
@pytest.mark.parametrize(
    "bad_name",
    [
        "../etc/passwd",
        "..\\windows\\system32",
        "foo/../../../bar",
        "skill/../other",
        "valid-name/../../../../etc/passwd",
        "has space",
        "UPPERCASE",
        "with/slash",
        "",
    ],
)
def test_reject_path_traversal_skill_names(skills_env, bad_name):
    """Invalid skill names must be rejected before creating files."""
    from app.skills.store import validate_skill_id

    with pytest.raises(ValueError):
        validate_skill_id(bad_name)


def test_import_rejects_path_traversal_filename(skills_env):
    """Import must not allow path traversal in filename."""
    with pytest.raises(ValueError):
        execute_import("../../../etc/passwd", "malicious content")

"""Tests for the Interactive Skills Manager: CRUD, import, toggle, slash trigger."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import get_settings
from app.main import app
from app.skills import SkillRegistry
from app.skills import store as skill_store


@pytest.fixture()
def skills_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    root = tmp_path / "skills"
    root.mkdir()
    state = tmp_path / "skills_state.json"
    monkeypatch.setenv("SKILLS_DIR", str(root))
    monkeypatch.setenv("SKILLS_STATE_PATH", str(state))
    get_settings.cache_clear()
    yield TestClient(app), root, state
    get_settings.cache_clear()


def test_create_list_read_update_delete(skills_env):
    client, root, _state = skills_env
    resp = client.put(
        "/api/skills/beam-check",
        json={
            "name": "Beam Check",
            "description": "Check beam capacity in SI units.",
            "keywords": ["beam", "slab"],
            "instructions": "1. Compute Mu.\n2. Compare with phi Mn.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["saved"] is True
    assert body["skill"]["id"] == "beam-check"
    assert body["skill"]["enabled"] is True
    assert body["skill"]["source"] == "Custom"
    assert body["skill"]["command"] == "/beam-check"
    assert body["skill"]["keywords"] == ["beam", "slab"]
    assert body["skill"]["instructions"].startswith("1. Compute Mu.")
    assert (root / "beam-check" / "SKILL.md").exists()

    listing = client.get("/api/skills").json()
    assert listing["count"] == 1
    item = listing["skills"][0]
    assert item["id"] == "beam-check"
    assert item["triggers"] == ["beam", "slab"]
    assert "raw_markdown" not in item
    assert "body" not in item

    detail = client.get("/api/skills/beam-check").json()
    assert detail["skill"]["raw_markdown"].startswith("---")
    assert "Compare with phi Mn" in detail["skill"]["body"]

    updated = client.put(
        "/api/skills/beam-check",
        json={
            "name": "Beam Check v2",
            "description": "Updated description.",
            "keywords": ["beam"],
            "instructions": "Updated instructions.",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["skill"]["name"] == "Beam Check v2"
    assert "Updated instructions" in (root / "beam-check" / "SKILL.md").read_text(encoding="utf-8")

    deleted = client.delete("/api/skills/beam-check")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == "beam-check"
    assert not (root / "beam-check" / "SKILL.md").exists()
    assert client.get("/api/skills/beam-check").status_code == 404
    assert client.delete("/api/skills/beam-check").status_code == 404


def test_import_raw_markdown_parses_frontmatter(skills_env):
    client, _root, _state = skills_env
    raw = """---
name: Slab Design
description: Slab design workflow.
keywords:
  - slab
  - rebar
---

Step 1: pick thickness.
"""
    resp = client.put("/api/skills/slab-design", json={"raw_markdown": raw})
    assert resp.status_code == 200
    skill = resp.json()["skill"]
    assert skill["name"] == "Slab Design"
    assert skill["description"] == "Slab design workflow."
    assert skill["keywords"] == ["slab", "rebar"]
    assert skill["instructions"] == "Step 1: pick thickness."


def test_toggle_persistence_and_matching_behaviour(skills_env):
    client, _root, state_file = skills_env
    client.put(
        "/api/skills/deploy-check",
        json={
            "name": "deploy-check",
            "description": "Safe deploy checklist.",
            "keywords": ["deploy"],
            "instructions": "FULL_BODY_DEPLOY_MARKER",
        },
    )
    enabled = client.patch("/api/skills/deploy-check/toggle", json={"enabled": False})
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is False
    assert "deploy-check" in state_file.read_text(encoding="utf-8")

    assert client.get("/api/skills").json()["skills"][0]["enabled"] is False

    registry = SkillRegistry(skills_dir=Path(get_settings().skills_dir))
    assert registry.list_skills() == []
    assert registry.match_skills("please /deploy-check this") == []
    assert "FULL_BODY_DEPLOY_MARKER" not in registry.format_index_for_context(
        prompt="please /deploy-check this"
    )

    back_on = client.patch("/api/skills/deploy-check/toggle", json={"enabled": True})
    assert back_on.status_code == 200
    assert back_on.json()["enabled"] is True
    assert [s.id for s in registry.match_skills("run deploy")] == ["deploy-check"]


def test_explicit_slash_skill_includes_instructions(skills_env):
    client, _root, _state = skills_env
    client.put(
        "/api/skills/steel-table",
        json={
            "name": "steel-table",
            "description": "Steel table lookup.",
            "keywords": ["rebar"],
            "instructions": "EXPLICIT_STEEL_BODY_MARKER",
        },
    )
    registry = SkillRegistry(skills_dir=Path(get_settings().skills_dir))
    matched = registry.match_skills("please use /steel-table now")
    assert [m.id for m in matched] == ["steel-table"]
    context = registry.format_index_for_context(prompt="please use /steel-table now")
    assert "EXPLICIT_STEEL_BODY_MARKER" in context
    assert "steel-table [matched]" in context
    # Without the slash token, the full body stays out of the index.
    plain = registry.format_index_for_context(prompt="hello there")
    assert "EXPLICIT_STEEL_BODY_MARKER" not in plain


def test_path_traversal_and_invalid_ids_rejected(skills_env, tmp_path: Path):
    client, root, _state = skills_env
    payload = {"name": "Bad", "description": "Bad", "keywords": [], "instructions": ""}
    for bad in ["Bad-ID", "has space", "a%2Fb", "%2E%2E%2Fevil"]:
        resp = client.put(f"/api/skills/{bad}", json=payload)
        assert resp.status_code == 400, bad
    assert not (tmp_path / "evil").exists()
    with pytest.raises(ValueError):
        skill_store.validate_skill_id("../../etc")
    with pytest.raises(ValueError):
        skill_store.upsert_skill("../escape", payload)
    assert (root / "..").resolve() == tmp_path
    assert not (tmp_path / "escape").exists()


def test_touched_code_files_stay_under_600_lines():
    root = Path(__file__).resolve().parent.parent
    touched = [
        "app/config.py",
        "app/skills/loader.py",
        "app/skills/state.py",
        "app/skills/store.py",
        "app/api/routes/skills.py",
        "app/api/routes/agent_tools.py",
        "web/js/skills.js",
        "web/js/skills_editor.js",
        "web/js/settings.js",
        "web/css/skills_ux.css",
        "tests/test_skills_manager.py",
    ]
    for rel in touched:
        count = len((root / rel).read_text(encoding="utf-8").splitlines())
        assert count < 600, f"{rel} has {count} lines"

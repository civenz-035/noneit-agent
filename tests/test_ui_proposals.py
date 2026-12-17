"""Tests for UI proposal routes: propose, confirm (backup + atomic write), guards."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.memory.ui_proposals import get_ui_proposal_store
from app.settings_store import clear_override


def _payload(target: str) -> dict:
    return {
        "target_file_path": target,
        "variants": [
            {
                "id": "variant-1",
                "title": "Clean",
                "description": "Simple layout",
                "code_content": "<div class='p-4'>Variant One</div>",
            },
            {
                "id": "variant-2",
                "title": "Bold",
                "description": "Bold layout",
                "code_content": "<div class='p-8 font-bold'>Variant Two</div>",
            },
        ],
    }


@pytest.fixture()
def env(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    prompts = ws / "data" / "prompts"
    prompts.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_ROOT", str(ws))
    monkeypatch.setenv("PROMPTS_DIR", str(prompts))
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    clear_override("WORKSPACE_ROOT")
    clear_override("PROMPTS_DIR")
    get_settings.cache_clear()
    get_ui_proposal_store().clear_proposal()
    with TestClient(app) as client:
        yield client, ws, prompts
    get_ui_proposal_store().clear_proposal()
    clear_override("WORKSPACE_ROOT")
    clear_override("PROMPTS_DIR")
    get_settings.cache_clear()


def test_confirm_creates_new_file_and_clears_proposal(env):
    client, ws, _ = env
    res = client.post("/api/agent/ui/propose", json=_payload("web/index.html"))
    assert res.status_code == 201

    confirm = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-2", "target_file_path": "web/index.html"},
    )
    assert confirm.status_code == 200
    body = confirm.json()
    assert body["status"] == "success"
    assert body["backup_path"] is None
    assert body["target_file"] == "web/index.html"
    written = ws / "web" / "index.html"
    assert written.read_text(encoding="utf-8").startswith("<div class='p-8")
    assert client.get("/api/agent/ui/propose").json() is None


def test_confirm_overwrites_existing_file_with_backup(env):
    client, ws, _ = env
    target = ws / "web" / "index.html"
    target.parent.mkdir(parents=True)
    target.write_text("<h1>old</h1>", encoding="utf-8")

    client.post("/api/agent/ui/propose", json=_payload("web/index.html"))
    confirm = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-1", "target_file_path": "web/index.html"},
    )
    assert confirm.status_code == 200
    backup_rel = confirm.json()["backup_path"]
    assert backup_rel and backup_rel.startswith(".backups/ui-proposals/")
    backup = ws / backup_rel
    assert backup.read_text(encoding="utf-8") == "<h1>old</h1>"
    assert "Variant One" in target.read_text(encoding="utf-8")


def test_confirm_404_without_proposal(env):
    client, _, _ = env
    res = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-1", "target_file_path": "web/index.html"},
    )
    assert res.status_code == 404


def test_confirm_404_unknown_variant(env):
    client, _, _ = env
    client.post("/api/agent/ui/propose", json=_payload("web/index.html"))
    res = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-9", "target_file_path": "web/index.html"},
    )
    assert res.status_code == 404
    assert client.get("/api/agent/ui/propose").json() is not None


def test_confirm_400_path_traversal_and_mismatch(env):
    client, _, _ = env
    client.post("/api/agent/ui/propose", json=_payload("web/index.html"))
    traversal = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-1", "target_file_path": "../outside.html"},
    )
    assert traversal.status_code == 400
    mismatch = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-1", "target_file_path": "web/other.html"},
    )
    assert mismatch.status_code == 400


def test_confirm_403_protected_prompts_dir(env):
    client, ws, prompts = env
    res = client.post("/api/agent/ui/propose", json=_payload("data/prompts/SOUL.md"))
    assert res.status_code == 201
    confirm = client.post(
        "/api/agent/ui/confirm",
        json={"variant_id": "variant-1", "target_file_path": "data/prompts/SOUL.md"},
    )
    assert confirm.status_code == 403
    assert not (ws / "data" / "prompts" / "SOUL.md").exists()
    assert client.get("/api/agent/ui/propose").json() is not None


def test_tool_invoke_saves_proposal_for_preview(env):
    """Regression: the agent calls the tool through invoke() with raw dict args."""
    import asyncio

    from app.tools.builtin.ui_proposals import ProposeUIVariantsTool

    client, _, _ = env
    tool = ProposeUIVariantsTool()
    output = asyncio.run(tool.invoke(_payload("web/header.html")))
    assert output.startswith("Saved UI proposal")
    assert "Preview panel" in output

    proposal = get_ui_proposal_store().get_proposal()
    assert proposal is not None
    assert proposal["target_file_path"] == "web/header.html"
    assert [v["id"] for v in proposal["variants"]] == ["variant-1", "variant-2"]
    assert proposal["variants"][0]["title"] == "Clean"

    # The Preview drawer polls this endpoint and needs code_content for each variant.
    fetched = client.get("/api/agent/ui/propose").json()
    assert fetched["proposal_id"] == proposal["proposal_id"]
    assert fetched["variants"][0]["code_content"].startswith("<div class='p-4'")


def test_tool_invoke_rejects_absolute_target(env):
    import asyncio

    from app.tools.builtin.ui_proposals import ProposeUIVariantsTool

    _, _, _ = env
    payload = _payload("/home/ubuntu/web/header.html")
    output = asyncio.run(ProposeUIVariantsTool().invoke(payload))
    assert output.startswith("Error: Access denied")
    assert get_ui_proposal_store().get_proposal() is None

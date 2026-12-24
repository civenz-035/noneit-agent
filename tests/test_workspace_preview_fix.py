"""Tests for Preview auto-fix recipes (non-technical error recovery)."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api.routes import workspace_preview, workspace_preview_fix, workspace_preview_projects
from app.config import get_settings
from app.main import app
from app.settings_store import clear_override


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_preview, "AUTOSTART_STORE", tmp_path / "autostart.json")
    monkeypatch.setattr(workspace_preview, "REGISTRY_STORE", tmp_path / "registry.json")
    monkeypatch.setattr(workspace_preview, "_started", {})
    monkeypatch.setattr(workspace_preview_projects, "PROJECTS_STORE", tmp_path / "projects.json")
    workspace_preview.clear_preview_override()
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()
    with TestClient(app) as test_client:
        yield test_client
    workspace_preview.clear_preview_override()
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()


def _use(client, path):
    res = client.post("/api/agent/workspace/root", json={"path": str(path)})
    assert res.status_code == 200


def test_autofix_switches_to_subdir_app(client, tmp_path):
    ws = tmp_path / "dice"
    frontend = ws / "frontend"
    frontend.mkdir(parents=True)
    (frontend / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}', encoding="utf-8"
    )
    api = ws / "api"
    api.mkdir()
    (api / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8"
    )
    _use(client, ws)
    assert client.get("/api/agent/workspace/preview/discover").json()["status"] == "empty"

    res = client.post(
        "/api/agent/workspace/preview/autofix",
        json={"error": "no startable app"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["fixed"] is True
    assert data["recipe"] == "select_subdir"
    assert data["next"] == "rediscover"
    assert data["workspace_root"] == str(ws.resolve())
    assert data["project"] == "frontend"
    assert data["app_root"] == str(frontend.resolve())

    after = client.get("/api/agent/workspace/preview/discover").json()
    assert after["tier"] == 3 and after["status"] == "unstarted"
    assert after["project"] == "frontend"
    assert after["workspace_root"] == str(ws.resolve())
    # Auto-fix selects a preview project; global WORKSPACE_ROOT must stay untouched.
    assert get_settings().workspace_root.resolve() == ws.resolve()


def test_autofix_runs_npm_install_when_node_modules_missing(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}', encoding="utf-8"
    )
    _use(client, ws)
    calls = []

    def _fake_run(cmd, cwd, timeout=0):
        calls.append((cmd, Path(cwd)))
        return 0, "added 42 packages"

    monkeypatch.setattr(workspace_preview_fix, "_run", _fake_run)

    res = client.post(
        "/api/agent/workspace/preview/autofix",
        json={"error": "sh: 1: vite: not found", "framework": "vite", "kind": "node"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["fixed"] is True
    assert data["recipe"] == "npm_install"
    assert data["next"] == "retry_start"
    assert calls and calls[0][0].startswith("npm install")
    assert calls[0][1] == ws.resolve()


def test_autofix_runs_pip_install_with_requirements(client, tmp_path, monkeypatch):
    ws = tmp_path / "svc"
    ws.mkdir()
    (ws / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8"
    )
    (ws / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    _use(client, ws)
    calls = []

    def _fake_run(cmd, cwd, timeout=0):
        calls.append(cmd)
        return 0, "Successfully installed fastapi"

    monkeypatch.setattr(workspace_preview_fix, "_run", _fake_run)

    res = client.post(
        "/api/agent/workspace/preview/autofix",
        json={"error": "ModuleNotFoundError: No module named 'fastapi'", "framework": "fastapi", "kind": "python"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["fixed"] is True
    assert data["recipe"] == "pip_install"
    assert data["next"] == "retry_start"
    cmd = calls[0]
    assert "-m" in cmd and "pip" in cmd and "install" in cmd and "-r" in cmd
    assert any(part.endswith("requirements.txt") for part in cmd)


def test_autofix_unmatched_returns_ai_prompt(client, tmp_path):
    ws = tmp_path / "empty"
    ws.mkdir()
    _use(client, ws)

    res = client.post(
        "/api/agent/workspace/preview/autofix",
        json={"error": "some unknown failure xyz"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["fixed"] is False
    assert data["recipe"] is None
    assert "some unknown failure xyz" in data["ai_prompt"]
    assert str(ws.resolve()) in data["ai_prompt"]

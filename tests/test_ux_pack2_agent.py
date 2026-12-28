"""Tests for UX Phase 2: default mode/worker/router settings + Agent pane auto-save."""
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def _isolate_settings_store(tmp_path, monkeypatch):
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(app)


def test_agent_settings_defaults_fall_back_to_legacy_approval_mode(monkeypatch):
    monkeypatch.delenv("DEFAULT_WORK_MODE", raising=False)
    monkeypatch.delenv("DEFAULT_WORKER", raising=False)
    monkeypatch.delenv("WORKER_ROUTER_MODEL", raising=False)
    monkeypatch.setenv("APPROVAL_MODE", "autopilot")
    get_settings.cache_clear()

    res = _client().get("/api/settings/agent")
    assert res.status_code == 200
    data = res.json()
    assert data["default_mode"] == "auto"
    assert data["default_worker"] == "auto"
    assert data["worker_router_model"] == ""
    assert data["router_model_uses_main_model"] is True
    assert set(data["available_modes"]) >= {"plan", "brief", "guided", "auto"}
    assert "auto" in data["available_workers"]


def test_agent_settings_env_default_worker_and_router_model(monkeypatch):
    monkeypatch.setenv("DEFAULT_WORK_MODE", "brief")
    monkeypatch.setenv("DEFAULT_WORKER", "coder")
    monkeypatch.setenv("WORKER_ROUTER_MODEL", "route-model")
    get_settings.cache_clear()

    data = _client().get("/api/settings/agent").json()
    assert data["default_mode"] == "brief"
    assert data["default_worker"] == "coder"
    assert data["worker_router_model"] == "route-model"
    assert data["router_model_uses_main_model"] is False


def test_agent_settings_post_normalizes_and_validates():
    client = _client()
    ok = client.post(
        "/api/settings/agent",
        json={"default_mode": " GUIDED ", "default_worker": "researcher", "worker_router_model": " mini "},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["default_mode"] == "guided"
    assert body["default_worker"] == "researcher"
    assert body["worker_router_model"] == "mini"

    # Invalid values are rejected and do not overwrite the saved ones.
    bad_mode = client.post("/api/settings/agent", json={"default_mode": "turbo"})
    assert bad_mode.status_code == 400
    bad_worker = client.post("/api/settings/agent", json={"default_worker": "astronaut"})
    assert bad_worker.status_code == 400

    still = client.get("/api/settings/agent").json()
    assert still["default_mode"] == "guided"
    assert still["default_worker"] == "researcher"
    assert still["worker_router_model"] == "mini"


def test_agent_settings_empty_values_clear_overrides(monkeypatch):
    monkeypatch.delenv("DEFAULT_WORK_MODE", raising=False)
    monkeypatch.delenv("DEFAULT_WORKER", raising=False)
    monkeypatch.delenv("WORKER_ROUTER_MODEL", raising=False)
    get_settings.cache_clear()
    client = _client()
    client.post(
        "/api/settings/agent",
        json={"default_mode": "plan", "default_worker": "coder", "worker_router_model": "router-x"},
    )

    cleared = client.post(
        "/api/settings/agent",
        json={"default_mode": "", "default_worker": "", "worker_router_model": ""},
    )
    assert cleared.status_code == 200
    body = cleared.json()
    assert body["default_worker"] == "auto"
    assert body["worker_router_model"] == ""
    assert body["router_model_uses_main_model"] is True
    assert body["default_mode"] in {"plan", "brief", "guided", "auto"}


def test_shared_options_use_saved_defaults():
    client = _client()
    client.post("/api/settings/agent", json={"default_mode": "auto", "default_worker": "coder"})
    options = client.get("/api/shared/options").json()
    assert options["default_mode"] == "auto"
    assert options["default_worker"] == "coder"


def test_settings_overview_lists_agent_settings():
    items = _client().get("/api/settings/overview").json()["items"]
    by_env = {item["env"]: item for item in items}
    assert by_env["DEFAULT_WORK_MODE"]["choices"] == ["plan", "brief", "guided", "auto"]
    assert "auto" in by_env["DEFAULT_WORKER"]["choices"]
    assert "WORKER_ROUTER_MODEL" in by_env


def test_ux_pack2_line_budgets():
    root = Path(__file__).resolve().parents[1]
    for rel in [
        "web/js/providers_ui.js",
        "web/js/providers_standard.js",
        "web/js/settings_agent_ux.js",
        "web/css/agent_settings.css",
        "app/api/routes/settings_agent.py",
    ]:
        lines = (root / rel).read_text(encoding="utf-8").splitlines()
        assert len(lines) < 600, f"{rel} has {len(lines)} lines"


def test_index_html_loads_agent_scripts_in_order():
    html = (Path(__file__).resolve().parents[1] / "web/index.html").read_text(encoding="utf-8")
    ux = html.index("/ui/js/settings_agent_ux.js")
    standard = html.index("/ui/js/providers_standard.js")
    providers = html.index("/ui/js/providers_ui.js")
    assert ux < standard < providers
    assert "/ui/css/agent_settings.css" in html


def test_agent_settings_js_debounce_and_endpoint():
    root = Path(__file__).resolve().parents[1]
    ux = (root / "web/js/settings_agent_ux.js").read_text(encoding="utf-8")
    standard = (root / "web/js/providers_standard.js").read_text(encoding="utf-8")
    assert "/api/settings/agent" in ux
    assert "600" in ux
    assert "/api/settings/overview" in standard
    assert "createAutoSaver" in standard
    assert "Save Settings" not in standard


def test_auto_saver_debounces_with_node():
    node = shutil.which("node")
    if not node:
        return
    root = Path(__file__).resolve().parents[1]
    script = (
        "const fs=require('fs'),vm=require('vm');"
        "const ctx={window:{},setTimeout,clearTimeout};"
        "vm.createContext(ctx);"
        f"vm.runInContext(fs.readFileSync({str(root / 'web/js/settings_agent_ux.js')!r},'utf8'),ctx);"
        "let calls=0;const saver=ctx.window.PARSettingsAgentUX.createAutoSaver({"
        "delayMs:20,save:async()=>{calls++;},statusEl:{className:'',textContent:''}});"
        "saver.schedule();saver.schedule();saver.schedule();"
        "setTimeout(()=>{if(calls!==1){console.error('expected 1 call, got '+calls);process.exit(1);}"
        "process.exit(0);},80);"
    )
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr

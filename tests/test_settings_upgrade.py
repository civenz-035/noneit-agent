"""Tests for upgraded Settings panes: Plugin Installer, Usage Dashboard, SSH Node actions."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import get_settings
from app.main import app
from app.observability.cost import CostLedger
from app.tools.plugin_installer import (
    PluginInstallError,
    delete_plugin,
    install_plugin,
    list_plugins_detailed,
    render_template,
)

ROOT = Path(__file__).resolve().parents[1]


def test_plugin_installer_lifecycle_and_validation(tmp_path: Path):
    plugins_dir = tmp_path / "plugins"

    # Install from template
    res = install_plugin(
        name="demo-echo",
        template="echo",
        description="Echo demo",
        plugins_dir=plugins_dir,
    )
    assert res["ok"] is True
    assert res["name"] == "demo-echo"
    assert "plugin_demo_echo" in res["registered_tools"]

    # Duplicate without overwrite is rejected
    with pytest.raises(PluginInstallError):
        install_plugin(name="demo-echo", template="echo", plugins_dir=plugins_dir)

    # Broken code fails validation and does not leave a file behind
    with pytest.raises(PluginInstallError):
        install_plugin(
            name="bad-plugin",
            code="raise RuntimeError('broken on import')",
            plugins_dir=plugins_dir,
        )
    assert not (plugins_dir / "bad-plugin.py").exists()

    # Path traversal / invalid name rejected
    for bad_name in ["../escape", "_private", "has space", "a/b"]:
        with pytest.raises(PluginInstallError):
            install_plugin(name=bad_name, template="blank", plugins_dir=plugins_dir)

    # Detailed listing includes structured plugins list
    report = list_plugins_detailed(plugins_dir=plugins_dir)
    assert report["plugins"][0]["name"] == "demo-echo"
    assert report["plugins"][0]["status"] == "loaded"
    assert "plugin_demo_echo" in report["plugins"][0]["tools"]

    # Delete removes plugin file cleanly
    assert delete_plugin("demo-echo", plugins_dir=plugins_dir) is True
    assert delete_plugin("demo-echo", plugins_dir=plugins_dir) is False


def test_plugin_template_renders_valid_code():
    for tpl in ("echo", "http_json", "blank"):
        code = render_template("my-sample", template=tpl, description="Sample tool")
        assert "plugin_my_sample" in code
        assert "TOOLS =" in code


def test_plugins_http_install_and_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    plugins_dir = tmp_path / "plugins"
    monkeypatch.setenv("PLUGINS_DIR", str(plugins_dir))
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            tpl = client.get("/api/tools/plugins/template?name=hello&template=echo")
            assert tpl.status_code == 200
            assert "plugin_hello" in tpl.json()["code"]

            inst = client.post(
                "/api/tools/plugins/install",
                json={"name": "hello", "template": "echo", "description": "Hi"},
            )
            assert inst.status_code == 200
            assert inst.json()["ok"] is True

            listing = client.get("/api/tools/plugins")
            assert listing.status_code == 200
            body = listing.json()
            assert body["plugins"][0]["name"] == "hello"
            assert "plugin_hello" in body["registered_tools"]

            rm = client.delete("/api/tools/plugins/hello")
            assert rm.status_code == 200
            assert rm.json()["deleted"] is True

            missing = client.delete("/api/tools/plugins/hello")
            assert missing.status_code == 404
    finally:
        get_settings.cache_clear()


def test_usage_summary_and_costs_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "traces.db"
    monkeypatch.setenv("TRACES_DB_PATH", str(db_path))
    get_settings.cache_clear()
    try:
        ledger = CostLedger(db_path=db_path)
        ledger.record(
            trace_id="t1",
            session_id="s1",
            model="model-a",
            usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            cost_usd=0.01,
        )
        ledger.record(
            trace_id="t2",
            session_id="s1",
            model="model-b",
            usage={"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300},
            cost_usd=0.02,
        )
        with TestClient(app) as client:
            resp = client.get("/api/agent/costs?days=7&limit=10")
        assert resp.status_code == 200
        data = resp.json()
        assert data["summary"]["days"] == 7
        assert data["summary"]["runs"] == 2
        assert data["summary"]["total_tokens"] == 450
        assert len(data["daily"]) == 7
        assert [m["model"] for m in data["by_model"]] == ["model-b", "model-a"]
    finally:
        get_settings.cache_clear()


def test_settings_ui_contracts_and_line_budget():
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    for marker in [
        'id="plugin-install-form"',
        'id="plugin-toggle-form"',
        'id="plugin-code"',
        'id="mcp-risk"',
        'data-mcp-preset="filesystem"',
        'id="usage-budgets"',
        'id="usage-chart"',
        'id="usage-models"',
        'id="usage-filter"',
        'id="usage-export-btn"',
        'id="node-form-delete-btn"',
    ]:
        assert marker in html, marker

    assert html.index("/ui/js/settings_plugins.js") < html.index("/ui/js/settings_extra.js")
    assert html.index("/ui/js/settings_usage.js") < html.index("/ui/js/settings_extra.js")

    for rel in [
        "app/tools/plugin_installer.py",
        "app/api/routes/agent_tools.py",
        "app/observability/cost.py",
        "app/api/routes/agent_sessions.py",
        "web/js/settings_plugins.js",
        "web/css/settings_plugins.css",
        "web/js/settings_usage.js",
        "web/css/settings_usage.css",
        "web/js/settings_extra.js",
        "web/js/settings_custom_nodes.js",
        "web/js/settings_nodes_manage.js",
    ]:
        lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        assert len(lines) < 600, f"{rel} has {len(lines)} lines"

"""Tests for workspace preview discovery (Phase 2)."""
import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api.routes import workspace_preview, workspace_preview_projects
from app.config import get_settings
from app.main import app
from app.settings_store import clear_override


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_preview, "AUTOSTART_STORE", tmp_path / "autostart.json")
    monkeypatch.setattr(workspace_preview, "REGISTRY_STORE", tmp_path / "registry.json")
    monkeypatch.setattr(workspace_preview_projects, "PROJECTS_STORE", tmp_path / "projects.json")
    monkeypatch.setattr(workspace_preview, "_started", {})
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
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


def test_static_site_discovered_and_served(client, tmp_path):
    ws = tmp_path / "ws"
    (ws / "web").mkdir(parents=True)
    (ws / "web" / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    _use(client, ws)

    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["tier"] == 2
    assert data["status"] == "static"
    served = client.get(data["app"]["url"])
    assert served.status_code == 200
    assert "<h1>hi</h1>" in served.text
    assert client.get("/api/agent/workspace/preview-static/../etc/passwd").status_code in (400, 404)


def test_static_preview_rewrites_root_relative_assets(client, tmp_path):
    ws = tmp_path / "ws"
    dist = ws / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<html><head><script type="module" src="/assets/app.js"></script>'
        '<link rel="stylesheet" href="/assets/app.css"></head>'
        '<body><a href="/about">About</a><img src="//cdn.example/x.png"></body></html>',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('ok')", encoding="utf-8")
    (assets / "app.css").write_text(
        "@font-face{src:url(/assets/font.woff2)} .x{background:url('/assets/bg.png')}",
        encoding="utf-8",
    )
    _use(client, ws)

    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["status"] == "static"
    html = client.get(data["app"]["url"]).text
    assert 'src="/api/agent/workspace/preview-static/dist/assets/app.js"' in html
    assert 'href="/api/agent/workspace/preview-static/dist/assets/app.css"' in html
    assert 'src="//cdn.example/x.png"' in html

    js = client.get("/api/agent/workspace/preview-static/dist/assets/app.js")
    assert js.status_code == 200
    assert js.headers["content-type"].startswith("text/javascript")

    css = client.get("/api/agent/workspace/preview-static/dist/assets/app.css").text
    assert "url(/api/agent/workspace/preview-static/dist/assets/font.woff2)" in css
    assert "url('/api/agent/workspace/preview-static/dist/assets/bg.png')" in css


def test_static_scan_skips_unreadable_directories(tmp_path, monkeypatch):
    from app.workspace.preview_detect import find_static_index

    ws = tmp_path / "ws"
    dist = ws / "dist"
    (dist / "lost+found").mkdir(parents=True)
    (dist / "app").mkdir()
    (dist / "app" / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")

    original_is_file = Path.is_file

    def guarded_is_file(self):
        if self.parent.name == "lost+found":
            raise PermissionError(13, "Permission denied", str(self))
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", guarded_is_file)
    assert find_static_index(ws) == dist / "app" / "index.html"


def test_unbuilt_tsx_folder_is_skipped(client, tmp_path):
    ws = tmp_path / "ws"
    (ws / "web" / "src").mkdir(parents=True)
    (ws / "web" / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    (ws / "web" / "src" / "App.tsx").write_text("export {}", encoding="utf-8")
    _use(client, ws)
    assert client.get("/api/agent/workspace/preview/discover").json()["status"] == "empty"


def test_unstarted_vite_app_detected(client, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}', encoding="utf-8"
    )
    _use(client, ws)
    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["tier"] == 3 and data["status"] == "unstarted"
    assert data["app"]["command"] == "npm run dev -- --port {port} --host 127.0.0.1"
    assert data["app"]["env"]["PORT"] == "{port}"


def test_unstarted_next_and_generic_node_commands(tmp_path: Path):
    nxt = tmp_path / "nxt"
    nxt.mkdir()
    (nxt / "package.json").write_text(
        '{"scripts": {"dev": "next dev"}, "dependencies": {"next": "14"}}', encoding="utf-8"
    )
    detected = workspace_preview._detect_unstarted(nxt)
    assert detected["command"] == "npm run dev -- -p {port} -H 127.0.0.1"

    generic = tmp_path / "generic"
    generic.mkdir()
    (generic / "package.json").write_text(
        '{"scripts": {"start": "node server.js"}}', encoding="utf-8"
    )
    detected = workspace_preview._detect_unstarted(generic)
    assert detected["command"] == "npm run start"
    assert detected["env"]["PORT"] == "{port}"


def test_start_preview_passes_chosen_port_to_node_command(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}', encoding="utf-8"
    )
    _use(client, ws)
    captured = {}

    class _FakeProc:
        pid = 4242

        def poll(self):
            return None

        def terminate(self):
            pass

    def _fake_popen(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs.get("env") or {}
        return _FakeProc()

    monkeypatch.setattr(workspace_preview, "_free_port", lambda: 51234)
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 51234)
    monkeypatch.setattr(workspace_preview.subprocess, "Popen", _fake_popen)

    res = client.post("/api/agent/workspace/preview/start")
    assert res.status_code == 200
    assert captured["command"] == "npm run dev -- --port 51234 --host 127.0.0.1"
    assert captured["env"]["PORT"] == "51234"
    assert res.json()["app"]["url"] == "http://127.0.0.1:51234"


def test_autostart_opt_in_persists_per_workspace(client, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    _use(client, ws)
    assert client.post("/api/agent/workspace/preview/autostart", json={"enabled": True}).status_code == 200
    assert client.get("/api/agent/workspace/preview/discover").json()["autostart"] is True
    client.post("/api/agent/workspace/preview/autostart", json={"enabled": False})
    assert client.get("/api/agent/workspace/preview/discover").json()["autostart"] is False


def test_running_server_from_registry_wins(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "web").mkdir(parents=True)
    (ws / "web" / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    _use(client, ws)
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 5123)
    workspace_preview._started[str(ws.resolve())] = {"port": 5123, "command": "npm run dev", "pid": 1}
    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["tier"] == 1 and data["app"]["url"] == "http://127.0.0.1:5123"


def test_open_preview_tool_file_and_url(client, tmp_path):
    from app.tools.builtin.preview_tool import OpenPreviewTool

    ws = tmp_path / "ws"
    ws.mkdir()
    html = ws / "header-preview.html"
    html.write_text("<h1>Header</h1>", encoding="utf-8")
    _use(client, ws)
    workspace_preview.clear_preview_override()

    async def _run():
        tool = OpenPreviewTool(workspace_root=ws)
        out = await tool.run(target="header-preview.html")
        assert "Opened 'header-preview.html'" in out

        data = client.get("/api/agent/workspace/preview/discover").json()
        assert data["tier"] == 0
        assert data["status"] == "static"
        assert data["app"]["url"] == "/api/agent/workspace/preview-static/header-preview.html"
        assert data["updated_at"] is not None

        url_out = await tool.run(target="http://127.0.0.1:4173", title="Vite App")
        assert "Vite App" in url_out
        data2 = client.get("/api/agent/workspace/preview/discover").json()
        assert data2["tier"] == 0
        assert data2["status"] == "running"
        assert data2["app"]["url"] == "http://127.0.0.1:4173"

        err_missing = await tool.run(target="missing.html")
        assert err_missing.startswith("Error:")

        err_escape = await tool.run(target="../outside.html")
        assert err_escape.startswith("Error:")

    asyncio.run(_run())
    workspace_preview.clear_preview_override()


def test_detect_unstarted_subdir_module_and_venv_python(tmp_path: Path):
    ws = tmp_path / "svc"
    (ws / "app").mkdir(parents=True)
    (ws / "app" / "main.py").write_text(
        "from fastapi import FastAPI\napi = FastAPI()\n", encoding="utf-8"
    )
    venv_py = ws / ".venv" / "bin" / "python"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("#!/bin/sh\n", encoding="utf-8")

    detected = workspace_preview._detect_unstarted(ws)
    assert detected is not None
    assert detected["framework"] == "fastapi"
    assert detected["entry"] == "app/main.py"
    assert detected["module"] == "app.main:api"
    assert "app.main:api" in detected["command"]
    assert str(venv_py) in detected["command"]


def test_parse_proc_net_tcp_matches_wildcard_and_excludes_4098():
    sample_v4 = (
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 00000000:1F40 00000000:0000 0A 00000000:00000000\n"  # 0.0.0.0:8000 LISTEN
        "   1: 0100007F:1002 00000000:0000 0A 00000000:00000000\n"  # 127.0.0.1:4098 LISTEN (blocked)
        "   2: 0100007F:1435 00000000:0000 01 00000000:00000000\n"  # 127.0.0.1:5173 ESTABLISHED
    )
    ports = workspace_preview._parse_proc_net_tcp(sample_v4, v6=False)
    assert 8000 in ports
    assert 4098 not in ports
    assert 5173 not in ports


def test_start_preview_includes_stderr_tail_on_crash(client, tmp_path: Path):
    ws = tmp_path / "crash"
    ws.mkdir()
    (ws / "main.py").write_text(
        "from fastapi import FastAPI\nraise RuntimeError('boom-preview-detail')\napp = FastAPI()\n",
        encoding="utf-8",
    )
    _use(client, ws)
    workspace_preview.clear_preview_override()

    res = client.post("/api/agent/workspace/preview/start")
    assert res.status_code == 500
    detail = res.json()["detail"]
    assert "app exited during startup" in detail
    assert "boom-preview-detail" in detail or "Error" in detail or "ModuleNotFoundError" in detail


def test_remote_app_host_binds_and_returns_preview_host_url(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}', encoding="utf-8"
    )
    _use(client, ws)
    real = get_settings()
    fake = type(
        "S", (), {"app_host": "198.51.100.10", "app_port": 8000, "workspace_root": real.workspace_root}
    )()
    monkeypatch.setattr(workspace_preview, "get_settings", lambda: fake)

    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["status"] == "unstarted"
    assert data["app"]["command"] == "npm run dev -- --port {port} --host 198.51.100.10"

    captured = {}

    class _FakeProc:
        pid = 4242

        def poll(self):
            return None

        def terminate(self):
            pass

    def _fake_popen(command, **kwargs):
        captured["command"] = command
        return _FakeProc()

    monkeypatch.setattr(workspace_preview, "_free_port", lambda: 51234)
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 51234)
    monkeypatch.setattr(workspace_preview.subprocess, "Popen", _fake_popen)

    res = client.post("/api/agent/workspace/preview/start")
    assert res.status_code == 200
    assert captured["command"] == "npm run dev -- --port 51234 --host 198.51.100.10"
    assert res.json()["app"]["url"] == "http://198.51.100.10:51234"
    assert workspace_preview._started[str(ws.resolve())]["host"] == "198.51.100.10"


def test_registry_url_honors_stored_host_and_legacy_entries_stay_loopback(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    _use(client, ws)
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 5123)
    key = str(ws.resolve())
    workspace_preview._started[key] = {"port": 5123, "command": "npm run dev", "pid": 1, "host": "198.51.100.10"}
    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["app"]["url"] == "http://198.51.100.10:5123"

    workspace_preview._started[key] = {"port": 5123, "command": "npm run dev", "pid": 1}
    data = client.get("/api/agent/workspace/preview/discover").json()
    assert data["app"]["url"] == "http://127.0.0.1:5123"


def test_self_workspace_fast_path_returns_tier1_ui(tmp_path: Path, monkeypatch):
    repo_root = workspace_preview._APP_REPO_ROOT
    monkeypatch.setattr(
        workspace_preview,
        "get_settings",
        lambda: type("S", (), {"workspace_root": repo_root, "app_port": 8000})(),
    )
    entry = workspace_preview._self_server_entry(repo_root)
    assert entry is not None
    assert entry["source"] == "self"
    assert entry["url"] == "/ui/"
    app_entry = workspace_preview._self_server_entry(repo_root / "app")
    assert app_entry is not None
    assert app_entry["source"] == "self"
    assert app_entry["url"] == "/ui/"
    assert workspace_preview._self_server_entry(tmp_path) is None


def test_detect_unstarted_when_workspace_is_package_dir(tmp_path: Path):
    pkg = tmp_path / "app"
    pkg.mkdir()
    (pkg / "main.py").write_text(
        "from fastapi import FastAPI\nfrom app.routes import router\napp = FastAPI()\n",
        encoding="utf-8",
    )
    detected = workspace_preview._detect_unstarted(pkg)
    assert detected is not None
    assert detected["module"] == "app.main:app"
    assert detected["cwd"] == str(tmp_path)
    assert "app.main:app" in detected["command"]


def test_rewrite_root_urls_adds_separator_when_prefix_lacks_slash():
    from app.workspace.preview_detect import rewrite_root_urls

    html = rewrite_root_urls(
        '<a href="/assets/app.js">x</a><img src=\'/a.png\'>', "/preview/p1"
    )
    assert '/preview/p1/assets/app.js' in html
    assert "/preview/p1/a.png" in html
    css = rewrite_root_urls("body{background:url(/assets/bg.png)}", "/preview/p1")
    assert "url(/preview/p1/assets/bg.png)" in css
    assert rewrite_root_urls('<a href="/x">', "/preview/p1/") == '<a href="/preview/p1/x">'

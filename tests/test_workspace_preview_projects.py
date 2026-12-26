"""Tests for explicit Preview project selection and session-scoped preview."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api.routes import workspace_preview, workspace_preview_projects
from app.config import get_settings
from app.main import app
from app.memory import SQLiteSessionStore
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


def _vite_app(directory: Path, *, marker: str = "vite") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "package.json").write_text(
        '{"scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}',
        encoding="utf-8",
    )
    (directory / "index.html").write_text(
        f"<html><body>{marker}</body></html>", encoding="utf-8"
    )


def _py_app(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8"
    )


def test_list_and_select_projects_persists_and_powers_discover(client, tmp_path):
    ws = tmp_path / "workspace"
    frontend = ws / "frontend"
    api = ws / "api"
    _vite_app(frontend)
    _py_app(api)
    (frontend / "src").mkdir()
    (frontend / "src" / "main.tsx").write_text("export {}", encoding="utf-8")
    _use(client, ws)

    listed = client.get("/api/agent/workspace/preview/projects")
    assert listed.status_code == 200
    data = listed.json()
    assert data["workspace_root"] == str(ws.resolve())
    assert data["selected"] == "."
    assert data["explicit"] is False
    paths = [entry["path"] for entry in data["projects"]]
    assert paths[0] == "."
    assert "frontend" in paths and "api" in paths
    assert not any(path.startswith("frontend/") for path in paths)
    front_entry = next(entry for entry in data["projects"] if entry["path"] == "frontend")
    assert front_entry["has_app"] is True
    assert front_entry["kind"] == "node"

    selected = client.post(
        "/api/agent/workspace/preview/projects/select",
        json={"project": "frontend"},
    )
    assert selected.status_code == 200
    assert selected.json()["selected"] == "frontend"
    assert selected.json()["explicit"] is True
    assert selected.json()["app_root"] == str(frontend.resolve())

    discover = client.get("/api/agent/workspace/preview/discover").json()
    assert discover["workspace_root"] == str(ws.resolve())
    assert discover["project"] == "frontend"
    assert discover["project_explicit"] is True
    assert discover["app_root"] == str(frontend.resolve())
    assert discover["status"] == "unstarted"
    assert any(entry["path"] == "frontend" for entry in discover["projects"])

    # Selection survives a fresh read and can be reset back to the workspace root.
    again = client.get("/api/agent/workspace/preview/projects").json()
    assert again["selected"] == "frontend" and again["explicit"] is True
    reset = client.post(
        "/api/agent/workspace/preview/projects/select", json={"project": "."}
    )
    assert reset.status_code == 200
    assert client.get("/api/agent/workspace/preview/discover").json()["status"] == "empty"


def test_select_rejects_paths_outside_workspace(client, tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside"
    _vite_app(outside)
    _use(client, ws)

    for bad in ("../outside", str(outside), "missing"):
        res = client.post(
            "/api/agent/workspace/preview/projects/select", json={"project": bad}
        )
        assert res.status_code == 400


def test_single_app_project_is_auto_selected(tmp_path):
    ws = tmp_path / "workspace"
    _vite_app(ws / "frontend")
    from app.workspace.preview_projects import list_preview_projects

    paths = [entry["path"] for entry in list_preview_projects(ws)]
    assert paths == [".", "frontend"]


def test_session_workspace_preview_is_isolated_and_serves_token_static(client, tmp_path):
    ws_global = tmp_path / "global"
    ws_global.mkdir()
    (ws_global / "index.html").write_text("<h1>global</h1>", encoding="utf-8")
    ws_session = tmp_path / "session-projects"
    frontend = ws_session / "frontend"
    (frontend / "assets").mkdir(parents=True)
    (frontend / "index.html").write_text(
        '<html><head><script type="module" src="/assets/app.js"></script></head>'
        "<body><h1>session app</h1></body></html>",
        encoding="utf-8",
    )
    (frontend / "assets" / "app.js").write_text("console.log('session')", encoding="utf-8")

    _use(client, ws_global)
    store = SQLiteSessionStore()
    store.set_session_workspace("sess-a", {"kind": "local", "root": str(ws_session)})

    # No session id keeps the global workspace + legacy static URL.
    legacy = client.get("/api/agent/workspace/preview/discover").json()
    assert legacy["workspace_root"] == str(ws_global.resolve())
    assert legacy["status"] == "static"
    assert legacy["app"]["url"] == "/api/agent/workspace/preview-static/index.html"
    assert client.get(legacy["app"]["url"]).text.find("global") >= 0

    scoped = client.get("/api/agent/workspace/preview/discover?session_id=sess-a").json()
    assert scoped["workspace_root"] == str(ws_session.resolve())
    assert scoped["project"] == "frontend"
    assert scoped["app_root"] == str(frontend.resolve())
    assert scoped["status"] == "static"
    url = scoped["app"]["url"]
    assert url.startswith("/api/agent/workspace/preview-static/r/")
    assert url.endswith("/frontend/index.html")

    html_res = client.get(url)
    assert html_res.status_code == 200
    assert "session app" in html_res.text
    assert "global" not in html_res.text
    token = url.split("/preview-static/r/", 1)[1].split("/", 1)[0]
    asset_url = f"/api/agent/workspace/preview-static/r/{token}/frontend/assets/app.js"
    assert f'src="{asset_url}"' in html_res.text
    asset = client.get(asset_url)
    assert asset.status_code == 200
    assert "console.log('session')" in asset.text

    # Forged / tampered root tokens are rejected.
    prefix, signature = token.split(".", 1)
    tampered = prefix + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
    bad = client.get(f"/api/agent/workspace/preview-static/r/{tampered}/frontend/index.html")
    assert bad.status_code == 400
    traversal = client.get(f"/api/agent/workspace/preview-static/r/{token}/%2e%2e/secret.txt")
    assert traversal.status_code in (400, 404)

    # An explicit root selection for the session workspace does not alter the global root.
    selected = client.post(
        "/api/agent/workspace/preview/projects/select?session_id=sess-a",
        json={"project": "."},
    )
    assert selected.status_code == 200
    scoped_empty = client.get("/api/agent/workspace/preview/discover?session_id=sess-a").json()
    assert scoped_empty["status"] == "empty"
    assert scoped_empty["workspace_root"] == str(ws_session.resolve())
    assert client.get("/api/agent/workspace/preview/discover").json()["status"] == "static"


def test_session_bound_autofix_does_not_mutate_global_workspace(client, tmp_path):
    ws_global = tmp_path / "global"
    ws_global.mkdir()
    ws_session = tmp_path / "session-projects"
    frontend = ws_session / "frontend"
    api = ws_session / "api"
    _vite_app(frontend)
    _py_app(api)
    _use(client, ws_global)
    SQLiteSessionStore().set_session_workspace(
        "sess-fix", {"kind": "local", "root": str(ws_session)}
    )

    res = client.post(
        "/api/agent/workspace/preview/autofix?session_id=sess-fix",
        json={"error": "no startable app"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["fixed"] is True
    assert data["recipe"] == "select_subdir"
    assert data["workspace_root"] == str(ws_session.resolve())
    assert data["project"] == "frontend"
    assert data["app_root"] == str(frontend.resolve())

    after = client.get("/api/agent/workspace/preview/discover?session_id=sess-fix").json()
    assert after["workspace_root"] == str(ws_session.resolve())
    assert after["project"] == "frontend"
    assert after["tier"] == 2 and after["status"] == "static"
    # Global workspace setting stayed on ws_global.
    assert get_settings().workspace_root.resolve() == ws_global.resolve()
    assert client.get("/api/agent/workspace/preview/discover").json()["workspace_root"] == str(
        ws_global.resolve()
    )


class _FakeSSHPreviewBackend:
    """Minimal SSH backend double for preview-over-backend tests."""

    kind = "ssh"
    node_id = "termux"
    root_path = "/data/data/com.termux/files/home"
    display_uri = "ssh://termux:/data/data/com.termux/files/home"

    def __init__(self):
        self.dirs = {".", "site", "site/assets"}
        self.files = {
            "site/index.html": b'<html><head><link href="/style.css"></head><body><script src="/app.js"></script></body></html>',
            "site/style.css": b"body{color:red}",
            "site/app.js": b"console.log('hi')",
        }

    async def is_dir(self, rel):
        norm = "." if rel in ("", ".") else rel.strip("/")
        return norm in self.dirs

    async def list_dir(self, rel, max_entries=None):
        from app.workspace.protocol import DirEntry

        norm = "." if rel in ("", ".") else rel.strip("/")
        prefix = "" if norm == "." else norm + "/"
        seen = {}
        for d in self.dirs:
            if d == "." or not d.startswith(prefix):
                continue
            rest = d[len(prefix):]
            if "/" not in rest:
                seen[rest] = DirEntry(name=rest, is_dir=True)
        for f in self.files:
            if f.startswith(prefix):
                rest = f[len(prefix):]
                if "/" not in rest:
                    seen[rest] = DirEntry(name=rest, is_dir=False)
        return list(seen.values())

    async def stat(self, rel):
        from app.workspace.protocol import FileStat

        norm = rel.strip("/")
        if norm in self.dirs:
            return FileStat(exists=True, is_dir=True)
        if norm in self.files:
            return FileStat(exists=True, is_file=True, size=len(self.files[norm]))
        return FileStat(exists=False)

    async def read_bytes(self, rel):
        return self.files[rel.strip("/")]


def test_ssh_workspace_preview_reads_through_backend(client, monkeypatch, tmp_path):
    from app.api.routes import workspace_shared

    sessions = SQLiteSessionStore(tmp_path / "sessions.db")
    sessions.set_session_workspace(
        "sess-ssh", {"kind": "ssh", "node": "termux", "root": "/data/data/com.termux/files/home"}
    )
    fake = _FakeSSHPreviewBackend()
    monkeypatch.setattr(
        workspace_preview_projects,
        "resolve_session_backend",
        lambda **kwargs: (fake, None, False),
    )

    listed = client.get("/api/agent/workspace/preview/projects?session_id=sess-ssh")
    assert listed.status_code == 200
    body = listed.json()
    assert body["workspace_root"] == fake.display_uri
    assert any(p["path"] == "site" and p["status"] == "static" for p in body["projects"])

    selected = client.post(
        "/api/agent/workspace/preview/projects/select?session_id=sess-ssh",
        json={"project": "site"},
    )
    assert selected.status_code == 200
    assert selected.json()["selected"] == "site"
    assert selected.json()["app_root"] == fake.display_uri + "/site"

    bad = client.post(
        "/api/agent/workspace/preview/projects/select?session_id=sess-ssh",
        json={"project": "../etc"},
    )
    assert bad.status_code == 400

    found = client.get("/api/agent/workspace/preview/discover?session_id=sess-ssh")
    assert found.status_code == 200
    data = found.json()
    assert data["tier"] == 2
    assert data["status"] == "static"
    url = data["app"]["url"]
    assert "/preview-static/r/" in url

    page = client.get(url)
    assert page.status_code == 200
    assert "/preview-static/r/" in page.text
    assert 'href="/style.css"' not in page.text
    assert 'src="/app.js"' not in page.text
    assert "/site/app.js" in page.text

    css = client.get(url.rsplit("/", 1)[0] + "/style.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]
    assert b"color:red" in css.content

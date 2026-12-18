"""Security and functional tests for the built-in Browser local proxy (Phase 3)."""
from fastapi.testclient import TestClient
import httpx
import pytest

from app.api.routes import workspace_browser, workspace_preview
from app.config import get_settings
from app.main import app
from app.settings_store import clear_override


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_preview, "AUTOSTART_STORE", tmp_path / "autostart.json")
    monkeypatch.setattr(workspace_preview, "REGISTRY_STORE", tmp_path / "registry.json")
    monkeypatch.setattr(workspace_preview, "_started", {})
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()
    with TestClient(app) as test_client:
        yield test_client
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()


def test_browser_proxy_requires_auth(client, monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "admin-secret")
    res = client.get(
        "/api/agent/workspace/browser/proxy",
        params={"url": "http://127.0.0.1:8000/ui/"},
    )
    assert res.status_code == 401


@pytest.mark.parametrize(
    "bad_url,expected_status",
    [
        ("http://169.254.169.254/latest/meta-data/", 403),
        ("https://example.com/", 403),
        ("http://user:pass@127.0.0.1:8000/", 400),
        ("file:///etc/passwd", 400),
        ("javascript:alert(1)", 400),
        ("http://127.0.0.1:59999/", 403),  # unauthorized port
    ],
)
def test_browser_proxy_blocks_ssrf_and_unauthorized_ports(client, bad_url, expected_status):
    res = client.get("/api/agent/workspace/browser/proxy", params={"url": bad_url})
    assert res.status_code == expected_status


def test_browser_proxy_injects_base_for_authorized_port(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    client.post("/api/agent/workspace/root", json={"path": str(ws)})
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 5173)
    workspace_preview._started[str(ws.resolve())] = {
        "port": 5173,
        "command": "npm run dev",
        "pid": 1,
    }

    class _FakeUpstream:
        status_code = 200
        headers = {"content-type": "text/html; charset=utf-8"}
        encoding = "utf-8"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_bytes(self):
            yield b"<html><head><title>App</title></head><body><h1>OK</h1></body></html>"

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None):
            assert "Authorization" not in (headers or {})
            assert "Cookie" not in (headers or {})
            return _FakeUpstream()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    res = client.get(
        "/api/agent/workspace/browser/proxy",
        params={"url": "http://127.0.0.1:5173/index.html"},
    )
    assert res.status_code == 200
    assert '<base href="http://127.0.0.1:5173/index.html">' in res.text
    assert res.headers.get("X-Par-Proxy-Target") == "http://127.0.0.1:5173/index.html"


def test_browser_proxy_blocks_redirect_to_external_host(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    client.post("/api/agent/workspace/root", json={"path": str(ws)})
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 5173)
    workspace_preview._started[str(ws.resolve())] = {
        "port": 5173,
        "command": "npm run dev",
        "pid": 1,
    }

    class _RedirectUpstream:
        status_code = 302
        headers = {"location": "http://169.254.169.254/latest/meta-data/"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None):
            return _RedirectUpstream()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    res = client.get(
        "/api/agent/workspace/browser/proxy",
        params={"url": "http://127.0.0.1:5173/"},
    )
    assert res.status_code == 403


def test_browser_proxy_blocks_sensitive_port_4098_and_metadata_ip(client, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    client.post("/api/agent/workspace/root", json={"path": str(ws)})
    monkeypatch.setattr(workspace_preview, "_is_port_listening", lambda port: port == 4098)
    workspace_preview._started[str(ws.resolve())] = {
        "port": 4098,
        "command": "proxy",
        "pid": 1,
    }

    res_port = client.get(
        "/api/agent/workspace/browser/proxy",
        params={"url": "http://127.0.0.1:4098/shutdown"},
    )
    assert res_port.status_code == 403

    res_meta = client.get(
        "/api/agent/workspace/browser/proxy",
        params={"url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert res_meta.status_code == 403

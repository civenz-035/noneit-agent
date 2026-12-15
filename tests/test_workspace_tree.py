"""Tests for the workspace tree/browse/root routes (Files panel + open folder)."""
from fastapi.testclient import TestClient
import pytest

from app.config import get_settings
from app.main import app
from app.settings_store import clear_override, load_overrides


@pytest.fixture()
def client():
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()
    with TestClient(app) as test_client:
        yield test_client
    clear_override("WORKSPACE_ROOT")
    get_settings.cache_clear()


@pytest.fixture()
def workspace(tmp_path):
    ws = tmp_path / "ws"
    (ws / "sub").mkdir(parents=True)
    (ws / "notes.md").write_text("# hi", encoding="utf-8")
    (ws / "sub" / "file.txt").write_text("hello", encoding="utf-8")
    return ws


def test_root_roundtrip_and_tree(client, workspace):
    res = client.post("/api/agent/workspace/root", json={"path": str(workspace)})
    assert res.status_code == 200
    assert res.json() == {"root": str(workspace), "source": "override"}
    assert load_overrides()["WORKSPACE_ROOT"] == str(workspace)

    got = client.get("/api/agent/workspace/root").json()
    assert got["root"] == str(workspace)
    assert got["source"] == "override"

    tree = client.get("/api/agent/workspace/tree").json()
    assert tree["root"] == str(workspace)
    names = [(e["name"], e["type"]) for e in tree["entries"]]
    assert ("sub", "dir") in names
    assert ("notes.md", "file") in names
    # dirs sort before files
    assert names.index(("sub", "dir")) < names.index(("notes.md", "file"))


def test_tree_reads_subdirectory_and_rejects_escape(client, workspace):
    client.post("/api/agent/workspace/root", json={"path": str(workspace)})

    sub = client.get("/api/agent/workspace/tree", params={"path": "sub"}).json()
    assert [e["name"] for e in sub["entries"]] == ["file.txt"]

    assert (
        client.get(
            "/api/agent/workspace/tree", params={"path": "../outside"}
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/agent/workspace/file", params={"path": "sub/../../secret"}
        ).status_code
        == 400
    )


def test_file_endpoint_returns_content(client, workspace):
    client.post("/api/agent/workspace/root", json={"path": str(workspace)})

    got = client.get("/api/agent/workspace/file", params={"path": "sub/file.txt"}).json()
    assert got["content"] == "hello"
    assert got["truncated"] is False
    assert got["path"] == "sub/file.txt"


def test_root_post_validates_and_resets(client, workspace):
    assert (
        client.post(
            "/api/agent/workspace/root", json={"path": str(workspace / "nope")}
        ).status_code
        == 400
    )

    client.post("/api/agent/workspace/root", json={"path": str(workspace)})
    reset = client.post("/api/agent/workspace/root", json={"path": ""}).json()
    assert reset["source"] == "env"
    assert "WORKSPACE_ROOT" not in load_overrides()


def test_browse_lists_arbitrary_directory(client, workspace):
    got = client.get("/api/agent/workspace/browse", params={"path": str(workspace)}).json()
    assert got["parent"] is not None
    names = [e["name"] for e in got["entries"]]
    assert "notes.md" in names
    assert "sub" in names


def test_reader_cannot_browse_or_set_root(client, monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "admin-token-1")
    monkeypatch.setenv("PAR_READONLY_TOKEN", "reader-token-1")
    assert client.post("/api/auth/login", json={"token": "reader-token-1"}).status_code == 200

    assert client.get("/api/agent/workspace/browse").status_code == 403
    assert (
        client.post("/api/agent/workspace/root", json={"path": "C:/"}).status_code == 403
    )

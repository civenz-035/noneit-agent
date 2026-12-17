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


def test_file_endpoint_flags_binary_content(client, workspace):
    client.post("/api/agent/workspace/root", json={"path": str(workspace)})
    (workspace / "blob.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    got = client.get("/api/agent/workspace/file", params={"path": "blob.bin"}).json()
    assert got["is_binary"] is True
    assert got["content"] == ""
    assert client.get("/api/agent/workspace/file", params={"path": "notes.md"}).json()["is_binary"] is False


def test_search_returns_nested_matches_and_skips_heavy_dirs(client, workspace):
    client.post("/api/agent/workspace/root", json={"path": str(workspace)})
    nested = workspace / "sub" / "deep" / "deeper"
    nested.mkdir(parents=True)
    (nested / "target_file.txt").write_text("x", encoding="utf-8")
    heavy = workspace / "node_modules" / "pkg"
    heavy.mkdir(parents=True)
    (heavy / "target_in_heavy.txt").write_text("x", encoding="utf-8")

    got = client.get("/api/agent/workspace/search", params={"query": "target"}).json()
    paths = [m["path"] for m in got["matches"]]
    assert "sub/deep/deeper/target_file.txt" in paths
    assert all("node_modules" not in p for p in paths)

    # directory name match reports the dir type
    dir_hits = client.get("/api/agent/workspace/search", params={"query": "deep"}).json()["matches"]
    assert any(m["path"] == "sub/deep" and m["type"] == "dir" for m in dir_hits)


def test_search_rejects_encoded_traversal_and_empty_query(client, workspace):
    client.post("/api/agent/workspace/root", json={"path": str(workspace)})
    assert client.get("/api/agent/workspace/search", params={"query": ""}).status_code == 422
    # tree/file endpoints reject URL-encoded traversal too (raw encoded query)
    assert client.get("/api/agent/workspace/tree?path=%2e%2e%2f").status_code == 400
    assert client.get("/api/agent/workspace/file?path=..%2f..%2fsecret").status_code == 400

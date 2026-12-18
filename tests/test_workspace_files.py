"""Tests for attaching workspace files as composer context."""
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.routes import workspace as workspace_route
from app.main import app

client = TestClient(app)


def _use_root(monkeypatch, root: Path) -> None:
    monkeypatch.setattr(
        workspace_route, "get_settings", lambda: SimpleNamespace(workspace_root=root)
    )


def test_read_workspace_file(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "notes.txt").write_text("hello context", encoding="utf-8")

    response = client.get("/api/agent/workspace/file", params={"path": "notes.txt"})

    assert response.status_code == 200
    data = response.json()
    assert data["path"] == "notes.txt"
    assert data["content"] == "hello context"
    assert data["truncated"] is False
    assert data["size"] == 13


def test_workspace_file_rejects_traversal(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path.parent / "secret.txt").write_text("nope", encoding="utf-8")

    response = client.get(
        "/api/agent/workspace/file", params={"path": "../secret.txt"}
    )

    assert response.status_code == 400


def test_workspace_file_missing_returns_404(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)

    response = client.get("/api/agent/workspace/file", params={"path": "missing.md"})

    assert response.status_code == 404


def test_workspace_file_truncates_large_files(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "big.log").write_text("x" * 70000, encoding="utf-8")

    response = client.get("/api/agent/workspace/file", params={"path": "big.log"})

    assert response.status_code == 200
    data = response.json()
    assert data["truncated"] is True
    assert len(data["content"]) == workspace_route.MAX_ATTACH_BYTES


def test_write_workspace_file_updates_content(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "notes.txt").write_text("before", encoding="utf-8")

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "notes.txt", "content": "after\nline two"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["path"] == "notes.txt"
    assert data["size"] == 14
    assert data["lines"] == 2
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "after\nline two"


def test_write_workspace_file_rejects_traversal(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "../outside.txt", "content": "nope"},
    )

    assert response.status_code == 400
    assert not (tmp_path.parent / "outside.txt").exists()


def test_write_workspace_file_missing_returns_404(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "nope.txt", "content": "hello"},
    )

    assert response.status_code == 404


def test_write_workspace_file_rejects_binary(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "img.png", "content": "text"},
    )

    assert response.status_code == 400


def test_write_workspace_file_rejects_large_existing_file(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "big.log").write_text("x" * 70000, encoding="utf-8")

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "big.log", "content": "text"},
    )

    assert response.status_code == 400
    assert (tmp_path / "big.log").read_text(encoding="utf-8") == "x" * 70000


def test_write_workspace_file_rejects_large_content(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "notes.txt").write_text("before", encoding="utf-8")

    response = client.put(
        "/api/agent/workspace/file",
        json={"path": "notes.txt", "content": "y" * 2_000_001},
    )

    assert response.status_code == 413
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "before"


def test_write_workspace_file_mtime_conflict_returns_409(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    target = tmp_path / "notes.txt"
    target.write_text("v1", encoding="utf-8")

    read_res = client.get("/api/agent/workspace/file", params={"path": "notes.txt"})
    assert read_res.status_code == 200
    mtime_v1 = read_res.json()["mtime"]

    # Simulate external edit with a different mtime
    import os
    target.write_text("v2", encoding="utf-8")
    os.utime(target, (mtime_v1 - 5.0, mtime_v1 - 5.0))

    conflict = client.put(
        "/api/agent/workspace/file",
        json={"path": "notes.txt", "content": "v3", "expected_mtime": mtime_v1},
    )
    assert conflict.status_code == 409
    assert target.read_text(encoding="utf-8") == "v2"

    fresh_mtime = target.stat().st_mtime
    ok = client.put(
        "/api/agent/workspace/file",
        json={"path": "notes.txt", "content": "v3", "expected_mtime": fresh_mtime},
    )
    assert ok.status_code == 200
    assert ok.json()["mtime"] > fresh_mtime
    assert target.read_text(encoding="utf-8") == "v3"

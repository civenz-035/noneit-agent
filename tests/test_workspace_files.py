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


def test_attach_endpoint_returns_file_payload(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / "notes.txt").write_text("hello folder", encoding="utf-8")

    response = client.get("/api/agent/workspace/attach", params={"path": "notes.txt"})

    assert response.status_code == 200
    data = response.json()
    assert data["kind"] == "file"
    assert data["path"] == "notes.txt"
    assert data["content"] == "hello folder"


def test_attach_folder_reads_text_and_skips_heavy_secret_binary(
    tmp_path: Path, monkeypatch
):
    _use_root(monkeypatch, tmp_path)
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "node_modules").mkdir()
    (project / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (project / "README.md").write_text("# Readme\n", encoding="utf-8")
    (project / ".env").write_text("TOKEN=secret", encoding="utf-8")
    (project / "node_modules" / "lib.js").write_text("ignored", encoding="utf-8")
    (project / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 50)

    response = client.get("/api/agent/workspace/attach", params={"path": "project"})

    assert response.status_code == 200
    data = response.json()
    assert data["kind"] == "folder"
    assert data["path"] == "project"
    assert [item["path"] for item in data["files"]] == [
        "project/src/app.py",
        "project/README.md",
    ]
    reasons = {item["path"]: item["reason"] for item in data["skipped"]}
    assert reasons["project/.env"] == "secret"
    assert reasons["project/node_modules"] == "ignored_dir"
    assert reasons["project/logo.png"] == "binary"
    assert "TOKEN" not in str(data)


def test_attach_folder_caps_file_count_and_total_bytes(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    folder = tmp_path / "many"
    folder.mkdir()
    for index in range(35):
        (folder / ("%02d.txt" % index)).write_text("x" * 2000, encoding="utf-8")

    response = client.get("/api/agent/workspace/attach", params={"path": "many"})

    assert response.status_code == 200
    data = response.json()
    assert len(data["files"]) <= 30
    assert sum(len(item["content"]) for item in data["files"]) <= 24_000
    assert data["truncated"] is True
    assert data["skipped_count"] > 0


def test_attach_endpoint_rejects_secret_file(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text("TOKEN=secret", encoding="utf-8")
    (tmp_path / ".env.local").write_text("TOKEN=secret2", encoding="utf-8")
    (tmp_path / "certs").mkdir()
    (tmp_path / "certs" / "server.pem").write_text("PRIVATE KEY", encoding="utf-8")
    (tmp_path / "id_rsa").write_text("PRIVATE KEY", encoding="utf-8")

    for path in (".env", ".env.local", "certs/server.pem", "id_rsa"):
        response = client.get("/api/agent/workspace/attach", params={"path": path})
        assert response.status_code == 400, path
        assert "secret" in response.json()["detail"].lower()
        assert "TOKEN" not in response.text and "PRIVATE KEY" not in response.text


def test_attach_endpoint_rejects_traversal(tmp_path: Path, monkeypatch):
    _use_root(monkeypatch, tmp_path)
    (tmp_path.parent / "outside.txt").write_text("nope", encoding="utf-8")

    response = client.get(
        "/api/agent/workspace/attach", params={"path": "../outside.txt"}
    )

    assert response.status_code == 400


def test_upload_attachment_reads_single_dropped_file():
    response = client.post(
        "/api/agent/workspace/upload",
        data={"paths": ["notes.txt"], "is_folder": "false"},
        files=[("files", ("notes.txt", b"dropped text", "text/plain"))],
    )

    assert response.status_code == 200
    data = response.json()
    assert data["kind"] == "file"
    assert data["path"] == "notes.txt"
    assert data["content"] == "dropped text"


def test_upload_attachment_folder_skips_binary_and_secret():
    response = client.post(
        "/api/agent/workspace/upload",
        data={
            "paths": ["drop/a.txt", "drop/.env", "drop/img.png", "drop/b.py"],
            "is_folder": "true",
            "root": "drop",
        },
        files=[
            ("files", ("a.txt", b"alpha", "text/plain")),
            ("files", (".env", b"TOKEN=secret", "text/plain")),
            ("files", ("img.png", b"\x89PNG\r\n\x1a\n\x00\x00", "image/png")),
            ("files", ("b.py", b"beta", "text/plain")),
        ],
    )

    assert response.status_code == 200
    data = response.json()
    assert data["kind"] == "folder"
    assert data["path"] == "drop"
    assert [item["path"] for item in data["files"]] == ["drop/a.txt", "drop/b.py"]
    assert {item["reason"] for item in data["skipped"]} == {"secret", "binary"}
    assert "TOKEN" not in str(data)


def test_upload_attachment_without_text_returns_400():
    response = client.post(
        "/api/agent/workspace/upload",
        data={"paths": ["img.png"], "is_folder": "false"},
        files=[("files", ("img.png", b"\x89PNG\r\n\x1a\n\x00", "image/png"))],
    )

    assert response.status_code == 400


def test_default_context_budget_keeps_attachment_sized_workspace_context():
    from app.memory.context import ContextManager

    context = ContextManager()
    prompt = context.assemble_system_prompt(
        "Core rule", workspace_context="W" * 60000
    )

    assert "## Workspace context" in prompt


def test_ui_wires_folder_attachments_drag_drop_and_context_menu():
    web = Path(__file__).resolve().parents[1] / "web" / "js"
    composer = (web / "composer.js").read_text(encoding="utf-8") + (
        web / "composer_attachments.js"
    ).read_text(encoding="utf-8")
    files = (web / "files.js").read_text(encoding="utf-8") + (
        web / "files_ops.js"
    ).read_text(encoding="utf-8")

    assert "/api/agent/workspace/attach" in composer
    assert "/api/agent/workspace/upload" in composer
    assert "application/x-par-workspace-path" in composer
    assert "application/x-par-workspace-path" in files
    assert "webkitGetAsEntry" in composer
    assert "draggable = true" in files
    assert 'addEventListener("contextmenu"' in files
    assert "แนบไฟล์นี้กับแชท" in files
    assert "แนบโฟลเดอร์นี้กับแชท" in files

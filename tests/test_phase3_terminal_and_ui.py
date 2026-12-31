"""Phase 3 tests: remote SSH PTY terminal routing and session workspace UI assets."""
import asyncio
import json
from pathlib import Path
from typing import Any, List, Optional, Tuple
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.memory import SQLiteSessionStore
from app.workspace import (
    NodeDescriptor,
    RemoteCapabilities,
    SSHConnectionPool,
    WorkspaceTarget,
)
from app.workspace.ssh_pty import (
    RemoteSSHPty,
    build_interactive_shell_command,
    build_interactive_startup_line,
)


class _FakeStreamReader:
    def __init__(self, chunks: List[bytes]) -> None:
        self._chunks: List[bytes] = list(chunks) + [b""]

    async def read(self, _n: int = 8192) -> bytes:
        await asyncio.sleep(0)
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


class _FakeStreamWriter:
    def __init__(self) -> None:
        self.writes: List[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    async def drain(self) -> None:
        return None


class _FakeSSHProcess:
    def __init__(self, chunks: List[bytes]) -> None:
        self.stdout = _FakeStreamReader(chunks)
        self.stdin = _FakeStreamWriter()
        self.resizes: List[Tuple[int, int]] = []
        self.closed = False
        self.exit_status = 0

    def change_terminal_size(self, cols: int, rows: int) -> None:
        self.resizes.append((cols, rows))

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


class _FakeSSHConn:
    def __init__(self, proc: _FakeSSHProcess) -> None:
        self.proc = proc
        self.commands: List[str] = []
        self.create_kwargs: List[dict] = []
        self.conn_closed = False

    async def create_process(self, command: Optional[str] = None, **kwargs: Any) -> _FakeSSHProcess:
        self.commands.append(command)
        self.create_kwargs.append(kwargs)
        return self.proc

    def is_closed(self) -> bool:
        return self.conn_closed

    def close(self) -> None:
        self.conn_closed = True


class _FakePool(SSHConnectionPool):
    def __init__(self, conn: Any, caps: RemoteCapabilities) -> None:
        super().__init__()
        self._fake_conn = conn
        self._fake_caps = caps
        self.close_all_called = False

    async def get(self, node: NodeDescriptor) -> Tuple[Any, RemoteCapabilities]:
        if isinstance(self._fake_conn, BaseException):
            raise self._fake_conn
        return self._fake_conn, self._fake_caps

    async def close_all(self) -> None:
        self.close_all_called = True


def _enable_terminal_settings(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ENABLE_TERMINAL", "true")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PAR_API_TOKEN", "")
    monkeypatch.setenv("WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    get_settings.cache_clear()


def test_build_interactive_shell_command_platforms():
    posix_caps = RemoteCapabilities(home_dir="/home/dev", platform_kind="posix")
    cmd, label, cwd = build_interactive_shell_command("/srv/app", posix_caps)
    assert "cd /srv/app" in cmd
    assert label == "ssh-shell"
    assert cwd == "/srv/app"
    assert build_interactive_startup_line("/srv/app", posix_caps) is None

    win_bash_caps = RemoteCapabilities(
        home_dir="/C:/Users/dev",
        platform_kind="windows",
        posix_shell="/C:/Program Files/Git/bin/bash.exe",
    )
    cmd_wb, label_wb, cwd_wb = build_interactive_shell_command(
        "C:/Users/dev/project", win_bash_caps
    )
    assert cmd_wb is None
    assert label_wb == "ssh"
    assert cwd_wb == "C:/Users/dev/project"
    startup_wb = build_interactive_startup_line("C:/Users/dev/project", win_bash_caps)
    assert startup_wb == 'cd "C:/Users/dev/project"'
    # No PowerShell-only cmdlet, no quoted executable path, no chained `&&`.
    assert "powershell" not in startup_wb.lower()
    assert "Set-Location" not in startup_wb
    assert "&&" not in startup_wb

    win_ps_caps = RemoteCapabilities(home_dir="/C:/Users/dev", platform_kind="windows")
    cmd_ps, label_ps, cwd_ps = build_interactive_shell_command(
        "C:/Users/dev/project", win_ps_caps
    )
    assert cmd_ps is None
    assert label_ps == "ssh"
    assert cwd_ps == "C:/Users/dev/project"

    tilde_cmd, _label, tilde_cwd = build_interactive_shell_command("~/proj", win_ps_caps)
    assert tilde_cmd is None
    assert tilde_cwd == "C:/Users/dev/proj"
    assert build_interactive_startup_line("~/proj", win_ps_caps) == 'cd "C:/Users/dev/proj"'


def test_terminal_ws_local_session_routes_to_session_dir(tmp_path: Path, monkeypatch):
    _enable_terminal_settings(tmp_path, monkeypatch)
    target_dir = tmp_path / "proj-local"
    target_dir.mkdir()

    store = SQLiteSessionStore()
    store.set_session_workspace(
        "s-local-term",
        {"kind": "local", "node": None, "root": str(target_dir)},
    )

    spawned_cwds: List[Path] = []

    class _FakeLocalShell:
        proc = None
        returncode = 0

        async def read(self) -> bytes:
            await asyncio.sleep(0.05)
            return b""

        async def write(self, _data: bytes) -> None:
            return None

        def resize(self, _cols: int, _rows: int) -> None:
            return None

        async def close(self) -> None:
            return None

    async def _fake_spawn(cwd: Path):
        spawned_cwds.append(cwd)
        return _FakeLocalShell()

    with patch("app.api.routes.workspace_terminal._spawn_shell", side_effect=_fake_spawn):
        client = TestClient(app)
        with client.websocket_connect(
            "/api/agent/workspace/terminal/ws?session_id=s-local-term&cols=100&rows=30"
        ) as ws:
            ready = json.loads(ws.receive_text())
            assert ready["type"] == "ready"
            assert Path(ready["cwd"]).resolve() == target_dir.resolve()
            exit_msg = json.loads(ws.receive_text())
            assert exit_msg["type"] == "exit"

    assert spawned_cwds == [target_dir.resolve()]
    get_settings.cache_clear()


def test_terminal_ws_ssh_session_bridges_io_and_preserves_pool(tmp_path: Path, monkeypatch):
    _enable_terminal_settings(tmp_path, monkeypatch)
    store = SQLiteSessionStore()
    store.set_session_workspace(
        "s-ssh-term",
        {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"},
    )

    fake_proc = _FakeSSHProcess([b"hello from remote\n"])
    fake_conn = _FakeSSHConn(fake_proc)
    fake_pool = _FakePool(
        fake_conn, RemoteCapabilities(home_dir="/home/dev", platform_kind="posix")
    )
    fake_node = NodeDescriptor(node_id="linux-worker", host="198.51.100.10", user="dev")

    from app.workspace.ssh_backend import SSHWorkspaceBackend

    fake_backend = SSHWorkspaceBackend(fake_node, "/srv/app", pool=fake_pool)
    fake_target = WorkspaceTarget(kind="ssh", root="/srv/app", node="linux-worker")

    with (
        patch(
            "app.api.routes.workspace_terminal.resolve_session_backend",
            return_value=(fake_backend, fake_target, False),
        ),
        patch(
            "app.api.routes.workspace_terminal.get_shared_ssh_pool",
            return_value=fake_pool,
        ),
    ):
        client = TestClient(app)
        with client.websocket_connect(
            "/api/agent/workspace/terminal/ws?session_id=s-ssh-term&cols=90&rows=25"
        ) as ws:
            ready = json.loads(ws.receive_text())
            assert ready["type"] == "ready"
            assert ready["cwd"] == "ssh://linux-worker:/srv/app"
            assert ready["shell"] == "ssh-shell"

            ws.send_text(json.dumps({"type": "resize", "cols": 120, "rows": 40}))
            ws.send_text(json.dumps({"type": "input", "data": "ls -la\n"}))

            output = json.loads(ws.receive_text())
            assert output["type"] == "output"
            assert "hello from remote" in output["data"]

            exit_msg = json.loads(ws.receive_text())
            assert exit_msg["type"] == "exit"

    assert len(fake_conn.commands) == 1
    assert "cd /srv/app" in fake_conn.commands[0]
    assert fake_proc.closed is True
    assert fake_conn.conn_closed is False
    assert fake_pool.close_all_called is False
    get_settings.cache_clear()


def test_terminal_ws_ssh_failure_sends_readable_error(tmp_path: Path, monkeypatch):
    _enable_terminal_settings(tmp_path, monkeypatch)
    fake_node = NodeDescriptor(node_id="linux-worker", host="198.51.100.99", user="dev")
    fake_pool = _FakePool(
        ConnectionError("unreachable host"),
        RemoteCapabilities(home_dir="/home/dev", platform_kind="posix"),
    )

    from app.workspace.ssh_backend import SSHWorkspaceBackend

    fake_backend = SSHWorkspaceBackend(fake_node, "/srv/app", pool=fake_pool)
    fake_target = WorkspaceTarget(kind="ssh", root="/srv/app", node="linux-worker")

    with (
        patch(
            "app.api.routes.workspace_terminal.resolve_session_backend",
            return_value=(fake_backend, fake_target, False),
        ),
        patch(
            "app.api.routes.workspace_terminal.get_shared_ssh_pool",
            return_value=fake_pool,
        ),
    ):
        client = TestClient(app)
        with client.websocket_connect(
            "/api/agent/workspace/terminal/ws?session_id=s-ssh-fail"
        ) as ws:
            err_frame = json.loads(ws.receive_text())
            assert err_frame["type"] == "output"
            assert "SSH connection failed" in err_frame["data"]
            assert "unreachable host" in err_frame["data"]
            exit_frame = json.loads(ws.receive_text())
            assert exit_frame["type"] == "exit"
            assert exit_frame["code"] == 1

    get_settings.cache_clear()


def test_ui_assets_and_shared_sessions_workspace_field(tmp_path: Path, monkeypatch):
    _enable_terminal_settings(tmp_path, monkeypatch)
    store = SQLiteSessionStore()
    store.set_session_workspace(
        "s-ui-badge",
        {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"},
    )

    client = TestClient(app)
    html_res = client.get("/ui/")
    assert html_res.status_code == 200
    assert "workspace_picker.css" in html_res.text
    assert "workspace_picker.js" in html_res.text

    css_parts = []
    for css_name in ("workspace_picker.css", "workspace_picker_browser.css"):
        css_res = client.get(f"/ui/css/{css_name}")
        assert css_res.status_code == 200
        css_parts.append(css_res.text)
    css_text = "".join(css_parts)
    assert "linear-gradient(135deg, #1769d2, #0b4faa)" in css_text
    assert "overflow-wrap: anywhere" in css_text
    assert "grid-template-columns: minmax(0, 5fr) minmax(0, 7fr)" in css_text
    assert "@media (max-width: 639px)" in css_text
    assert "height: 100dvh" in css_text
    assert "grid-template-columns: minmax(0, 1fr)" in css_text
    assert "overflow-y: auto" in css_text
    assert "min-height: 180px" in css_text
    mobile_css_res = client.get("/ui/css/mobile_fixes.css")
    assert mobile_css_res.status_code == 200
    assert "height: auto;" in mobile_css_res.text
    assert "max-width: min(240px, calc(100vw - 180px))" in mobile_css_res.text

    js_res = client.get("/ui/js/workspace_picker.js")
    assert js_res.status_code == 200
    picker_helpers_res = client.get("/ui/js/workspace_picker_helpers.js")
    assert picker_helpers_res.status_code == 200
    js_text = picker_helpers_res.text + js_res.text
    assert "label: active.node" in js_text
    assert "label: `${active.node} · ${folder}`" not in js_text
    open_picker = js_text.index("async function open()")
    assert js_text.index(
        "if (state.sessionId) await refreshSessionWorkspace(state.sessionId);",
        open_picker,
    ) < js_text.index("await loadNodes();", open_picker)
    assert "const ICONS =" in js_text
    assert "https://" not in js_text

    preview_js = client.get("/ui/js/preview_app.js")
    assert preview_js.status_code == 200
    for mode in (
        "mobile: { width: 390, height: 844",
        "tablet: { width: 820, height: 1180",
        "desktop: { width: 1280, height: 800",
    ):
        assert mode in preview_js.text

    files_js = client.get("/ui/js/files.js")
    assert files_js.status_code == 200
    files_sync_js = client.get("/ui/js/files_path_sync.js")
    assert files_sync_js.status_code == 200
    assert 'mode === "folder" && window.PARWorkspacePicker?.open' in (files_js.text + files_sync_js.text)

    sessions_res = client.get("/api/shared/sessions")
    assert sessions_res.status_code == 200
    sessions = sessions_res.json()["sessions"]
    match = next((s for s in sessions if s["session_id"] == "s-ui-badge"), None)
    assert match is not None
    assert match["workspace"] == {
        "kind": "ssh",
        "node": "linux-worker",
        "root": "/srv/app",
        "display_uri": "ssh://linux-worker:/srv/app",
    }
    get_settings.cache_clear()


def test_remote_ssh_pty_resize_and_write_unit():
    async def _run():
        proc = _FakeSSHProcess([b"ok"])
        conn = _FakeSSHConn(proc)
        pool = _FakePool(
            conn, RemoteCapabilities(home_dir="/home/dev", platform_kind="posix")
        )
        node = NodeDescriptor(node_id="mobile-edge", host="198.51.100.20", user="edge")
        pty = RemoteSSHPty(node, "~", pool=pool, cols=80, rows=24)
        await pty.start()
        pty.resize(132, 42)
        await pty.write(b"pwd\n")
        chunk = await pty.read()
        await pty.close()
        assert chunk == b"ok"
        assert proc.resizes == [(132, 42)]
        assert proc.stdin.writes == [b"pwd\n"]
        assert proc.closed is True
        assert conn.conn_closed is False

    asyncio.run(_run())


def test_terminal_ws_output_decodes_split_multibyte_utf8(tmp_path: Path, monkeypatch):
    _enable_terminal_settings(tmp_path, monkeypatch)
    payload = "─┼ box 😀 done".encode("utf-8")

    class _ChunkedShell:
        proc = None
        returncode = 0

        def __init__(self) -> None:
            self._chunks = [payload[i:i + 1] for i in range(3)]
            self._chunks += [payload[3:7], payload[7:11], payload[11:], b""]

        async def read(self) -> bytes:
            await asyncio.sleep(0)
            return self._chunks.pop(0) if self._chunks else b""

        async def write(self, _data: bytes) -> None:
            return None

        def resize(self, _cols: int, _rows: int) -> None:
            return None

        async def close(self) -> None:
            return None

    async def _fake_spawn(cwd: Path):
        return _ChunkedShell()

    with patch("app.api.routes.workspace_terminal._spawn_shell", side_effect=_fake_spawn):
        client = TestClient(app)
        with client.websocket_connect(
            "/api/agent/workspace/terminal/ws?cols=80&rows=24"
        ) as ws:
            assert json.loads(ws.receive_text())["type"] == "ready"
            chunks: List[str] = []
            while True:
                msg = json.loads(ws.receive_text())
                if msg["type"] == "output":
                    chunks.append(msg["data"])
                elif msg["type"] == "exit":
                    break
    total = "".join(chunks)
    assert total == payload.decode("utf-8")
    assert "\ufffd" not in total
    get_settings.cache_clear()

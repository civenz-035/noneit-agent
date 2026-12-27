"""Unit tests for the zero-hardcode app/workspace backend package and tool wiring."""
import asyncio
import base64
from pathlib import Path
import posixpath
import stat as stat_mod
import sys
import types
from typing import Any, Dict, List, Optional

import pytest

from app.tools.builtin import (
    EditFileTool,
    ListDirTool,
    ReadFileTool,
    RunCommandTool,
    SearchTextTool,
    WriteFileTool,
    create_default_registry,
)
from app.workspace import (
    LocalWorkspaceBackend,
    NodeDescriptor,
    NodeMeshResolver,
    RemoteCapabilities,
    SSHConnectionPool,
    SSHWorkspaceBackend,
    WorkspaceTarget,
    assert_not_sensitive,
    create_workspace_backend,
    expand_posix_defaults,
    resolve_local_path,
    resolve_remote_path,
    to_msys_posix_path,
    to_windows_native_path,
    to_windows_sftp_path,
)


# ---------------------------------------------------------------------------
# Fake asyncssh primitives for isolated unit testing
# ---------------------------------------------------------------------------


class _FakeAttrs:
    def __init__(self, permissions: int, size: int = 0, mtime: float = 100.0) -> None:
        self.permissions = permissions
        self.size = size
        self.mtime = mtime


class _FakeDirEntry:
    def __init__(self, filename: str, attrs: _FakeAttrs) -> None:
        self.filename = filename
        self.attrs = attrs


class _FakeSFTPHandle:
    def __init__(self, fs: Dict[str, bytes], path: str, mode: str) -> None:
        self._fs = fs
        self._path = path
        self._mode = mode

    async def __aenter__(self) -> "_FakeSFTPHandle":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def read(self) -> bytes:
        if self._path not in self._fs:
            raise FileNotFoundError(self._path)
        return self._fs[self._path]

    async def write(self, data: bytes) -> None:
        self._fs[self._path] = data if isinstance(data, bytes) else str(data).encode("utf-8")


class _FakeSFTPClient:
    def __init__(self, home_dir: str, files: Dict[str, bytes], dirs: set) -> None:
        self.home_dir = home_dir
        self.files = files
        self.dirs = dirs

    async def __aenter__(self) -> "_FakeSFTPClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def realpath(self, path: str) -> str:
        return self.home_dir if path == "." else path

    async def stat(self, path: str) -> _FakeAttrs:
        norm = path.replace("\\", "/").rstrip("/") or "/"
        if norm in self.dirs or norm == self.home_dir.rstrip("/"):
            return _FakeAttrs(stat_mod.S_IFDIR | 0o755)
        if norm in self.files:
            return _FakeAttrs(stat_mod.S_IFREG | 0o644, size=len(self.files[norm]))
        raise FileNotFoundError(norm)

    async def mkdir(self, path: str) -> None:
        self.dirs.add(path.replace("\\", "/").rstrip("/"))

    async def readdir(self, path: str) -> List[_FakeDirEntry]:
        norm = path.replace("\\", "/").rstrip("/")
        if norm not in self.dirs and norm != self.home_dir.rstrip("/"):
            raise FileNotFoundError(norm)
        seen: Dict[str, _FakeDirEntry] = {}
        prefix = norm + "/"
        for fpath, data in self.files.items():
            if fpath.startswith(prefix):
                rest = fpath[len(prefix) :]
                if "/" not in rest:
                    seen[rest] = _FakeDirEntry(
                        rest, _FakeAttrs(stat_mod.S_IFREG | 0o644, size=len(data))
                    )
        for dpath in self.dirs:
            if dpath.startswith(prefix):
                rest = dpath[len(prefix) :]
                if rest and "/" not in rest:
                    seen[rest] = _FakeDirEntry(rest, _FakeAttrs(stat_mod.S_IFDIR | 0o755))
        return list(seen.values())

    def open(self, path: str, mode: str) -> _FakeSFTPHandle:
        norm = path.replace("\\", "/")
        if "r" in mode and norm not in self.files:
            raise FileNotFoundError(norm)
        return _FakeSFTPHandle(self.files, norm, mode)


class _FakeProc:
    def __init__(self, exit_status: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.exit_status = exit_status
        self.stdout = stdout
        self.stderr = stderr


class _FakeSSHConnection:
    def __init__(
        self,
        home_dir: str,
        files: Optional[Dict[str, bytes]] = None,
        dirs: Optional[set] = None,
        cmd_handler: Any = None,
    ) -> None:
        self.home_dir = home_dir
        self.files: Dict[str, bytes] = dict(files or {})
        self.dirs: set = set(dirs or set())
        self.dirs.add(home_dir.rstrip("/"))
        self.commands: List[str] = []
        self._cmd_handler = cmd_handler
        self._closed = False

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True

    async def wait_closed(self) -> None:
        return None

    def start_sftp_client(self) -> _FakeSFTPClient:
        return _FakeSFTPClient(self.home_dir, self.files, self.dirs)

    async def run(self, command: str, check: bool = False) -> _FakeProc:
        self.commands.append(command)
        if self._cmd_handler is not None:
            return self._cmd_handler(command)
        return _FakeProc(exit_status=0, stdout="ok")


def _install_fake_asyncssh(monkeypatch: pytest.MonkeyPatch, connect_fn: Any) -> None:
    mod = types.ModuleType("asyncssh")
    mod.connect = connect_fn  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "asyncssh", mod)


# ---------------------------------------------------------------------------
# 1. node_mesh.py tests
# ---------------------------------------------------------------------------


def test_node_mesh_generic_env_and_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORKER_HOST", raising=False)
    monkeypatch.setenv("WORKER_USER", "deploy")
    nodes_dir = tmp_path / "nodes"
    nodes_dir.mkdir()
    (nodes_dir / "linux-worker.node.env").write_text(
        "\n".join(
            [
                "export NODE_LINUX_WORKER_HOST=${WORKER_HOST:-linux-worker.example.internal}",
                "NODE_LINUX_WORKER_IP='198.51.100.10'",
                'NODE_LINUX_WORKER_USER="${WORKER_USER:-ops}"',
                "NODE_LINUX_WORKER_PORT=2222",
                "NODE_LINUX_WORKER_PLATFORM=posix",
                "NODE_LINUX_WORKER_ALIASES=lw,worker-1",
                "NODE_LINUX_WORKER_BOOKMARKS=Workspace=~/projects,Logs=/var/log",
                "NODE_LINUX_WORKER_ROLE=build",
            ]
        ),
        encoding="utf-8",
    )
    # Filename stem differs from NODE_<TAG>_* prefix -> alias auto-bound.
    (nodes_dir / "win-workstation.node.env").write_text(
        "\n".join(
            [
                "NODE_WIN_HOST=win-box.example.internal",
                "NODE_WIN_IP=203.0.113.25",
                "NODE_WIN_USER=engineer",
            ]
        ),
        encoding="utf-8",
    )

    ssh_cfg = tmp_path / "ssh_config"
    ssh_cfg.write_text(
        "\n".join(
            [
                "Host *",
                "  ServerAliveInterval 60",
                "",
                "Host mobile-edge edge-alt",
                "  HostName 198.51.100.42",
                "  User edgeuser",
                "  Port 8022",
            ]
        ),
        encoding="utf-8",
    )

    resolver = NodeMeshResolver(
        nodes_dirs=[nodes_dir],
        ssh_config_path=ssh_cfg,
        self_node_id="linux-worker",
    )
    nodes = resolver.load_nodes()
    assert set(nodes.keys()) == {"linux-worker", "win-workstation", "mobile-edge"}

    lw = nodes["linux-worker"]
    assert lw.host == "linux-worker.example.internal"
    assert lw.ip == "198.51.100.10"
    assert lw.user == "deploy"
    assert lw.port == 2222
    assert lw.platform == "posix"
    assert lw.bookmarks == (("Workspace", "~/projects"), ("Logs", "/var/log"))
    assert resolver.resolve("lw") == lw
    assert resolver.is_self("linux-worker") is True
    assert resolver.is_self("win-workstation") is False

    win = resolver.resolve("win")
    assert win is not None
    assert win.node_id == "win-workstation"
    assert win.ip == "203.0.113.25"

    mob = resolver.resolve("edge-alt")
    assert mob is not None
    assert mob.source == "ssh_config"
    assert mob.port == 8022
    assert mob.user == "edgeuser"


def test_expand_posix_defaults_uses_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NONEIT_TEST_HOST", "host-a.example.test")
    assert expand_posix_defaults("${NONEIT_TEST_HOST:-fallback}") == "host-a.example.test"
    monkeypatch.delenv("NONEIT_TEST_HOST", raising=False)
    assert expand_posix_defaults("${NONEIT_TEST_HOST:-fallback}") == "fallback"


# ---------------------------------------------------------------------------
# 2. security.py tests
# ---------------------------------------------------------------------------


def test_security_sensitive_and_path_guards(tmp_path: Path) -> None:
    for blocked in (".env", "sub/.env.local", ".ssh/id_ed25519", "authorized_keys", "data/prompts/SOUL.md", "secret.enc"):
        with pytest.raises(PermissionError):
            assert_not_sensitive(blocked)

    # Safe template allowed.
    assert_not_sensitive(".env.example")

    # Local traversal blocked.
    with pytest.raises(PermissionError):
        resolve_local_path(tmp_path, "../escape.txt")

    # Remote traversal blocked.
    with pytest.raises(PermissionError):
        resolve_remote_path("/home/dev/proj", "../../etc/passwd", platform_kind="posix")

    # Windows SFTP <-> MSYS <-> native conversion.
    assert to_windows_sftp_path(r"C:\Users\dev\proj") == "/C:/Users/dev/proj"
    assert to_windows_sftp_path("/c/Users/dev/proj") == "/C:/Users/dev/proj"
    assert to_msys_posix_path("/C:/Users/dev/proj") == "/c/Users/dev/proj"
    assert to_msys_posix_path(r"C:\Users\dev\proj") == "/c/Users/dev/proj"
    assert to_windows_native_path("/c/Users/dev/proj") == r"C:\Users\dev\proj"
    assert (
        resolve_remote_path("/C:/Users/dev/proj", "app/main.py", platform_kind="windows")
        == "/C:/Users/dev/proj/app/main.py"
    )
    with pytest.raises(PermissionError):
        resolve_remote_path("/C:/Users/dev/proj", "../secret.txt", platform_kind="windows")


# ---------------------------------------------------------------------------
# 3. LocalWorkspaceBackend + tools end-to-end
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_backend_and_tools_end_to_end(tmp_path: Path) -> None:
    registry = create_default_registry(workspace_root=tmp_path)
    write_tool = WriteFileTool(workspace_root=tmp_path)
    read_tool = ReadFileTool(workspace_root=tmp_path)
    edit_tool = EditFileTool(workspace_root=tmp_path)
    list_tool = ListDirTool(workspace_root=tmp_path)
    search_tool = SearchTextTool(workspace_root=tmp_path)
    shell_tool = RunCommandTool(workspace_root=tmp_path)

    assert "Successfully wrote" in await write_tool.run("notes/hello.txt", "hello world\nline two\n")
    assert "1: hello world" in await read_tool.run("notes/hello.txt", start_line=1, end_line=1)
    assert "Replaced 1 occurrence(s)" in await edit_tool.run("notes/hello.txt", "world", "agent")
    assert "notes/" in await list_tool.run(".")
    assert "notes/hello.txt:1: hello agent" in await search_tool.run("hello agent")
    shell_out = await shell_tool.run(f'"{sys.executable}" -c "print(42)"')
    assert "exit_code: 0" in shell_out and "42" in shell_out

    # Self-node SSH target bypasses SSH when root exists locally.
    resolver = NodeMeshResolver(nodes_dirs=[], ssh_config_path=tmp_path / "missing", self_node_id="linux-worker")
    backend = create_workspace_backend(
        WorkspaceTarget(kind="ssh", node="linux-worker", root=str(tmp_path)),
        resolver=resolver,
    )
    assert isinstance(backend, LocalWorkspaceBackend)
    assert registry.get("read_file") is not None


# ---------------------------------------------------------------------------
# 4. SSHConnectionPool + SSHWorkspaceBackend with mocked asyncssh
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ssh_pool_capability_probe_and_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: List[str] = []

    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        attempts.append(kwargs["host"])
        if kwargs["host"] == "win-workstation.example.internal":
            raise asyncio.TimeoutError("primary DNS timeout")
        return _FakeSSHConnection(
            home_dir="/C:/Users/engineer",
            dirs={"/C:/Users/engineer", "/C:/Users/engineer/projects"},
            files={"/C:/Program Files/Git/bin/bash.exe": b""},
        )

    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool(connect_timeout=1.0)
    node = NodeDescriptor(
        node_id="win-workstation",
        host="win-workstation.example.internal",
        ip="203.0.113.25",
        user="engineer",
    )

    _, caps = await pool.get(node)
    assert attempts == ["win-workstation.example.internal", "203.0.113.25"]
    assert caps.platform_kind == "windows"
    assert caps.home_dir == "/C:/Users/engineer"
    assert caps.posix_shell == "/C:/Program Files/Git/bin/bash.exe"
    await pool.close_all()


@pytest.mark.asyncio
async def test_ssh_pool_detects_posix_and_android(monkeypatch: pytest.MonkeyPatch) -> None:
    async def connect_posix(**kwargs: Any) -> _FakeSSHConnection:
        return _FakeSSHConnection(home_dir="/home/ops")

    _install_fake_asyncssh(monkeypatch, connect_posix)
    pool = SSHConnectionPool()
    _, posix_caps = await pool.get(NodeDescriptor(node_id="linux-worker", host="198.51.100.10"))
    assert posix_caps.platform_kind == "posix"
    await pool.close_all()

    async def connect_android(**kwargs: Any) -> _FakeSSHConnection:
        return _FakeSSHConnection(home_dir="/data/data/com.termux/files/home")

    _install_fake_asyncssh(monkeypatch, connect_android)
    pool2 = SSHConnectionPool()
    _, android_caps = await pool2.get(NodeDescriptor(node_id="mobile-edge", host="198.51.100.20"))
    assert android_caps.platform_kind == "android"
    await pool2.close_all()


@pytest.mark.asyncio
async def test_ssh_backend_sftp_crud_search_and_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    def cmd_handler(cmd: str) -> _FakeProc:
        if "rg --line-number" in cmd:
            return _FakeProc(
                exit_status=0,
                stdout="/home/ops/workspace/notes/thai.txt:1: สวัสดี \"agent\"\n",
            )
        return _FakeProc(exit_status=0, stdout="remote-ok")

    fake_conn = _FakeSSHConnection(
        home_dir="/home/ops",
        dirs={"/home/ops", "/home/ops/workspace", "/home/ops/projects"},
        cmd_handler=cmd_handler,
    )

    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        return fake_conn

    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool()
    node = NodeDescriptor(node_id="linux-worker", host="198.51.100.10", user="ops")
    backend = SSHWorkspaceBackend(node, "/home/ops/workspace", pool=pool)

    write_tool = WriteFileTool(workspace_backend=backend)
    read_tool = ReadFileTool(workspace_backend=backend)
    edit_tool = EditFileTool(workspace_backend=backend)
    search_tool = SearchTextTool(workspace_backend=backend)
    shell_tool = RunCommandTool(workspace_backend=backend)

    payload = 'สวัสดี "world"\nline two\n'
    assert "Successfully wrote" in await write_tool.run("notes/thai.txt", payload)
    assert '1: สวัสดี "world"' in await read_tool.run("notes/thai.txt")
    assert "Replaced 1 occurrence(s)" in await edit_tool.run("notes/thai.txt", "world", "agent")
    assert '1: สวัสดี "agent"' in await read_tool.run("notes/thai.txt")

    search_out = await search_tool.run("สวัสดี")
    assert "notes/thai.txt:1:" in search_out

    shell_out = await shell_tool.run("echo remote-ok")
    assert "exit_code: 0" in shell_out and "remote-ok" in shell_out
    assert any(posixpath.normpath("/home/ops/workspace") in c for c in fake_conn.commands)

    # Sensitive file access blocked before touching SFTP.
    assert "Error: Access denied" in await read_tool.run(".env")

    bookmarks = await backend.list_bookmarks()
    assert any(b.label == "Projects" for b in bookmarks)
    await pool.close_all()


@pytest.mark.asyncio
async def test_ssh_pool_detects_msys_home_and_msys2_bash(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        return _FakeSSHConnection(
            home_dir="/c/Users/User",
            dirs={"/c/Users/User"},
            files={"/C:/msys64/usr/bin/bash.exe": b""},
        )

    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool(connect_timeout=1.0)
    node = NodeDescriptor(node_id="msys2", host="window", port=24, user="User")
    _, caps = await pool.get(node)
    assert caps.platform_kind == "windows"
    assert caps.posix_shell == "/C:/msys64/usr/bin/bash.exe"
    await pool.close_all()


def test_windows_shell_command_encoding_survives_native_shells() -> None:
    backend = SSHWorkspaceBackend(
        NodeDescriptor(node_id="git-bash", host="window", port=23, user="User"),
        "/C:/Users/User/project",
        pool=SSHConnectionPool(),
    )
    caps = RemoteCapabilities(
        home_dir="/C:/Users/User",
        platform_kind="windows",
        posix_shell="/C:/Program Files/Git/bin/bash.exe",
    )
    command = backend._build_shell_command('echo "hi" && cat "a b.txt"', "/C:/Users/User/project", caps)
    assert command.startswith("powershell.exe ")
    assert " -EncodedCommand " in command
    assert " -c '" not in command

    encoded = command.split(" -EncodedCommand ", 1)[1]
    ps_script = base64.b64decode(encoded).decode("utf-16-le")
    assert "'C:\\Program Files\\Git\\bin\\bash.exe'" in ps_script
    payload = ps_script.split("FromBase64String('", 1)[1].split("')", 1)[0]
    inner = base64.b64decode(payload).decode("utf-8")
    assert inner == "cd /c/Users/User/project && echo \"hi\" && cat \"a b.txt\""

    ps_only = backend._build_shell_command(
        "Get-ChildItem",
        "/C:/Users/User/project",
        RemoteCapabilities(home_dir="/C:/Users/User", platform_kind="windows"),
    )
    decoded_ps = base64.b64decode(ps_only.split(" -EncodedCommand ", 1)[1]).decode("utf-16-le")
    assert decoded_ps == "Set-Location -LiteralPath 'C:\\Users\\User\\project'; Get-ChildItem"

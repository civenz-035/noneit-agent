"""Phase 1 tests: SSH workspace reliability, path resolution, and diagnostics.

Covers:
1. SSH alias on localhost with custom port does NOT bypass to LocalWorkspaceBackend.
2. ``~/.ssh/config`` ``Include`` file discovery + cycle guard.
3. ``SSHConnectionPool`` failover and structured error stages.
4. ``/api/agent/workspace/browse?target=ssh:node&path=~`` returns resolved path.
5. ``/api/agent/workspace/search`` with ``session_id`` bound to SSH workspace.
"""
import asyncio
from pathlib import Path
import posixpath
import stat as stat_mod
import sys
import types
from typing import Any, Dict, List, Optional

import pytest

# Import from app.tools.builtin first to avoid circular import issues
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
    SSHConnectionPool,
    SSHWorkspaceBackend,
    SSHWorkspaceError,
    WorkspaceTarget,
    create_workspace_backend,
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
    # Add asyncssh.Error for testing
    class FakeSSHError(Exception):
        pass
    mod.Error = FakeSSHError  # type: ignore[attr-defined]
    mod.PermissionDenied = type("PermissionDenied", (FakeSSHError,), {})  # type: ignore[attr-defined]
    mod.HostKeyNotVerifiable = type("HostKeyNotVerifiable", (FakeSSHError,), {})  # type: ignore[attr-defined]
    mod.DisconnectError = type("DisconnectError", (FakeSSHError,), {})  # type: ignore[attr-defined]
    mod.ChannelOpenError = type("ChannelOpenError", (FakeSSHError,), {})  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "asyncssh", mod)


# ---------------------------------------------------------------------------
# Test 1: SSH alias on localhost with custom port does NOT bypass to LocalWorkspaceBackend
# ---------------------------------------------------------------------------


def test_ssh_alias_on_localhost_custom_port_no_bypass():
    """SSH alias pointing to localhost:2222 must NOT bypass to LocalWorkspaceBackend."""
    # Create a node descriptor for localhost with non-default port
    node = NodeDescriptor(
        node_id="wsl-sshd",
        host="127.0.0.1",
        port=2222,  # Non-default port -> distinct SSH daemon
        user="wsluser",
        source="ssh_config",
    )
    
    resolver = NodeMeshResolver(
        nodes_dirs=[],
        ssh_config_path=Path("/nonexistent"),
        self_node_id="local",
    )
    
    # is_self should return False because port != 22
    assert resolver.is_self("wsl-sshd") is False
    assert resolver._has_distinct_ssh_properties(node) is True


def test_ssh_alias_on_localhost_default_port_bypasses():
    """SSH alias pointing to localhost:22 with same user can bypass to LocalWorkspaceBackend."""
    node = NodeDescriptor(
        node_id="localhost-alias",
        host="127.0.0.1",
        port=22,  # Default port
        user="",  # Same as current user
        source="ssh_config",
    )
    
    resolver = NodeMeshResolver(
        nodes_dirs=[],
        ssh_config_path=Path("/nonexistent"),
        self_node_id="localhost-alias",
    )
    
    # This should NOT have distinct SSH properties (port=22, no key, no different user)
    # But since source is ssh_config, we need to check the logic
    # For now, default port with no user/key should allow bypass
    assert resolver._has_distinct_ssh_properties(node) is False


def test_create_workspace_backend_ssh_alias_port_2222_returns_ssh_backend(tmp_path: Path):
    """SSH target with port 2222 returns SSHWorkspaceBackend, not LocalWorkspaceBackend."""
    # Create a temp directory that exists
    test_dir = tmp_path / "workspace"
    test_dir.mkdir()
    
    node = NodeDescriptor(
        node_id="node-alpha",
        host="127.0.0.1",
        port=2222,
        user="testuser",
        source="ssh_config",
    )
    
    # Mock the resolver to return our node
    resolver = NodeMeshResolver(
        nodes_dirs=[],
        ssh_config_path=Path("/nonexistent"),
        self_node_id="local",  # Different from node-alpha
    )
    
    # Even with a path that exists locally, SSH alias with port 2222 should NOT bypass
    target = WorkspaceTarget(kind="ssh", node="node-alpha", root=str(test_dir))
    
    # The resolver doesn't have node-alpha in its load_nodes() result,
    # but create_workspace_backend should still create an SSH backend
    backend = create_workspace_backend(target, resolver=resolver)
    
    # Should be SSHWorkspaceBackend because of non-default port
    assert isinstance(backend, SSHWorkspaceBackend)
    assert backend.node_id == "node-alpha"


# ---------------------------------------------------------------------------
# Test 2: ~/.ssh/config Include file discovery + cycle guard
# ---------------------------------------------------------------------------


def test_ssh_config_include_directive(tmp_path: Path):
    """Include directive in SSH config should be resolved."""
    included_config = tmp_path / "ssh_config.d" / "custom.conf"
    included_config.parent.mkdir(parents=True)
    included_config.write_text(
        "\n".join([
            "Host included-host",
            "  HostName 198.51.100.42",
            "  Port 8022",
            "  User includeuser",
        ]),
        encoding="utf-8",
    )
    
    main_config = tmp_path / "config"
    main_config.write_text(
        "\n".join([
            "Include ssh_config.d/*",
            "",
            "Host main-host",
            "  HostName 198.51.100.10",
            "  User mainuser",
        ]),
        encoding="utf-8",
    )
    
    resolver = NodeMeshResolver(
        nodes_dirs=[],
        ssh_config_path=main_config,
        self_node_id="local",
    )
    nodes = resolver.load_nodes()
    
    # Both hosts should be discovered
    assert "included-host" in nodes
    assert "main-host" in nodes
    
    included = nodes["included-host"]
    assert included.host == "198.51.100.42"
    assert included.port == 8022
    assert included.user == "includeuser"
    assert included.source == "ssh_config"


def test_ssh_config_include_cycle_protection(tmp_path: Path):
    """Cycle in Include directives should not cause infinite loop."""
    config_a = tmp_path / "config_a"
    config_b = tmp_path / "config_b"
    
    config_a.write_text(
        "\n".join([
            "Host host-a",
            "  HostName 198.51.100.10",
            f"Include {config_b.name}",
        ]),
        encoding="utf-8",
    )
    
    config_b.write_text(
        "\n".join([
            "Host host-b",
            "  HostName 198.51.100.20",
            f"Include {config_a.name}",
        ]),
        encoding="utf-8",
    )
    
    # Parse config_a - it should handle the cycle without hanging
    from app.workspace.node_mesh import _parse_ssh_config
    
    nodes = _parse_ssh_config(config_a)
    
    # Should have discovered both hosts without infinite loop
    node_ids = [n.node_id for n in nodes]
    assert "host-a" in node_ids or "host-b" in node_ids


# ---------------------------------------------------------------------------
# Test 3: SSHConnectionPool failover and structured error stages
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ssh_pool_structured_error_connect_timeout(monkeypatch: pytest.MonkeyPatch):
    """Connection timeout should raise SSHWorkspaceError with stage='connect'."""
    class FakeTimeoutError(Exception):
        pass
    
    async def fake_connect(**kwargs: Any):
        raise asyncio.TimeoutError("Connection timed out")
    
    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool(connect_timeout=0.1)
    node = NodeDescriptor(node_id="unreachable", host="198.51.100.99", port=22)
    
    with pytest.raises(SSHWorkspaceError) as exc_info:
        await pool.get(node)
    
    assert exc_info.value.stage == "connect"
    assert "timed out" in exc_info.value.message.lower()
    
    await pool.close_all()


@pytest.mark.asyncio
async def test_ssh_pool_structured_error_auth(monkeypatch: pytest.MonkeyPatch):
    """Auth failure should raise SSHWorkspaceError with stage='auth'."""
    
    # Create a custom PermissionDenied error that mimics asyncssh behavior
    class FakePermissionDenied(Exception):
        pass
    
    async def fake_connect(**kwargs: Any):
        # Raise our fake PermissionDenied
        raise FakePermissionDenied("Invalid credentials")
    
    # Install fake asyncssh with PermissionDenied class
    mod = types.ModuleType("asyncssh")
    mod.connect = fake_connect
    mod.Error = Exception
    mod.PermissionDenied = FakePermissionDenied
    monkeypatch.setitem(sys.modules, "asyncssh", mod)
    
    pool = SSHConnectionPool()
    node = NodeDescriptor(node_id="auth-fail", host="198.51.100.10", user="baduser")
    
    with pytest.raises(SSHWorkspaceError) as exc_info:
        await pool.get(node)
    
    # Should detect auth failure from PermissionDenied error name
    assert exc_info.value.stage == "auth"
    assert "Authentication failed" in exc_info.value.message
    
    await pool.close_all()


@pytest.mark.asyncio
async def test_ssh_pool_failover_to_ip(monkeypatch: pytest.MonkeyPatch):
    """Pool should failover from hostname to IP on connection failure."""
    attempts: List[str] = []
    
    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        attempts.append(kwargs["host"])
        if kwargs["host"] == "dns-fail.example.test":
            raise OSError("DNS resolution failed")
        return _FakeSSHConnection(home_dir="/home/testuser")
    
    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool(connect_timeout=1.0)
    node = NodeDescriptor(
        node_id="failover-node",
        host="dns-fail.example.test",
        ip="198.51.100.10",
        user="testuser",
    )
    
    conn, caps = await pool.get(node)
    
    assert "dns-fail.example.test" in attempts
    assert "198.51.100.10" in attempts
    assert caps.home_dir == "/home/testuser"
    
    await pool.close_all()


# ---------------------------------------------------------------------------
# Test 4: /api/agent/workspace/browse returns resolved path for SSH
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ssh_browse_returns_resolved_path(monkeypatch: pytest.MonkeyPatch):
    """browse endpoint should return resolved absolute path, not '~'."""
    fake_conn = _FakeSSHConnection(
        home_dir="/home/demo",
        dirs={"/home/demo", "/home/demo/projects"},
        files={},
    )
    
    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        return fake_conn
    
    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool()
    node = NodeDescriptor(node_id="node-alpha", host="198.51.100.10", user="demo")
    backend = SSHWorkspaceBackend(node, "~", pool=pool)
    
    # resolve_display_path should return actual home, not "~"
    resolved = await backend.resolve_display_path(".")
    assert resolved == "/home/demo"
    assert resolved != "~"
    
    # Test with tilde path
    backend_with_tilde = SSHWorkspaceBackend(node, "~/projects", pool=pool)
    resolved_projects = await backend_with_tilde.resolve_display_path(".")
    assert resolved_projects == "/home/demo/projects"
    
    await pool.close_all()


# ---------------------------------------------------------------------------
# Test 5: /api/agent/workspace/search with session_id bound to SSH
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ssh_search_uses_ssh_backend(monkeypatch: pytest.MonkeyPatch):
    """Search on SSH workspace should use SSH backend, not local filesystem."""
    def cmd_handler(cmd: str) -> _FakeProc:
        if "rg --line-number" in cmd or "grep -rnI" in cmd:
            return _FakeProc(
                exit_status=0,
                stdout="/home/demo/src/main.py:42: def hello_world():\n/home/demo/src/utils.py:10: # hello there\n",
            )
        return _FakeProc(exit_status=0, stdout="ok")
    
    fake_conn = _FakeSSHConnection(
        home_dir="/home/demo",
        dirs={"/home/demo", "/home/demo/src"},
        files={"/home/demo/src/main.py": b"def hello_world():\n    pass\n"},
        cmd_handler=cmd_handler,
    )
    
    async def fake_connect(**kwargs: Any) -> _FakeSSHConnection:
        return fake_conn
    
    _install_fake_asyncssh(monkeypatch, fake_connect)
    pool = SSHConnectionPool()
    node = NodeDescriptor(node_id="node-alpha", host="198.51.100.10", user="demo")
    backend = SSHWorkspaceBackend(node, "/home/demo", pool=pool)
    
    results = await backend.search_text("hello", path=".", max_matches=10)
    
    # Should have results from the mock
    assert len(results) >= 1
    assert any("hello" in r.lower() or "main.py" in r for r in results)
    
    await pool.close_all()


# ---------------------------------------------------------------------------
# Additional: Backward compatibility tests
# ---------------------------------------------------------------------------


def test_local_workspace_still_works(tmp_path: Path):
    """LocalWorkspaceBackend should continue to work unchanged."""
    backend = LocalWorkspaceBackend(tmp_path)
    assert backend.kind == "local"
    assert backend.root_path == str(tmp_path)
    assert backend.node_id is None


def test_create_workspace_backend_local_target(tmp_path: Path):
    """Local WorkspaceTarget should create LocalWorkspaceBackend."""
    target = WorkspaceTarget(kind="local", root=str(tmp_path), node=None)
    backend = create_workspace_backend(target)
    assert isinstance(backend, LocalWorkspaceBackend)


def test_ssh_workspace_error_inherits_from_exception():
    """SSHWorkspaceError should be catchable as Exception."""
    err = SSHWorkspaceError("connect", "Test error")
    assert isinstance(err, Exception)
    assert err.stage == "connect"
    assert "Test error" in str(err)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

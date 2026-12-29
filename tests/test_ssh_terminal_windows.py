"""Focused tests for remote SSH interactive terminal startup (Windows + POSIX)."""
import asyncio
from typing import Any, List, Optional, Tuple

from app.workspace import (
    NodeDescriptor,
    RemoteCapabilities,
    SSHConnectionPool,
)
from app.workspace.ssh_pty import (
    RemoteSSHPty,
    build_interactive_shell_command,
    build_interactive_startup_line,
    resolve_effective_root,
)
from app.workspace.security import to_windows_native_path


class _Reader:
    async def read(self, _n: int = 8192) -> bytes:
        return b""


class _Writer:
    def __init__(self) -> None:
        self.writes: List[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    async def drain(self) -> None:
        return None


class _Proc:
    def __init__(self) -> None:
        self.stdout = _Reader()
        self.stdin = _Writer()
        self.closed = False
        self.exit_status = 0

    def change_terminal_size(self, _cols: int, _rows: int) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


class _Conn:
    def __init__(self, proc: _Proc) -> None:
        self.proc = proc
        self.commands: List[Optional[str]] = []
        self.create_kwargs: List[dict] = []
        self.conn_closed = False

    async def create_process(self, command: Optional[str] = None, **kwargs: Any) -> _Proc:
        self.commands.append(command)
        self.create_kwargs.append(kwargs)
        return self.proc

    def is_closed(self) -> bool:
        return self.conn_closed

    def close(self) -> None:
        self.conn_closed = True


class _Pool(SSHConnectionPool):
    def __init__(self, conn: _Conn, caps: RemoteCapabilities) -> None:
        super().__init__()
        self._conn = conn
        self._caps = caps

    async def get(self, node: NodeDescriptor) -> Tuple[Any, RemoteCapabilities]:
        return self._conn, self._caps


def _start(root_path: str, caps: RemoteCapabilities) -> Tuple[_Conn, _Proc, RemoteSSHPty]:
    proc = _Proc()
    conn = _Conn(proc)
    node = NodeDescriptor(node_id="demo-node", host="198.51.100.25", user="demo")
    pty = RemoteSSHPty(node, root_path, pool=_Pool(conn, caps))

    async def _run() -> None:
        await pty.start()
        await pty.close()

    asyncio.run(_run())
    return conn, proc, pty


def test_windows_root_opens_shell_channel_without_quoted_program_path():
    caps = RemoteCapabilities(
        home_dir="/C:/Users/demo",
        platform_kind="windows",
        posix_shell="/C:/Program Files/Git/bin/bash.exe",
    )
    conn, proc, pty = _start("/C:/Users/demo/projects", caps)

    assert conn.commands == [None]
    assert "program files" not in repr(conn.commands).lower()
    assert pty.shell_name == "ssh"
    assert pty.effective_cwd == "C:/Users/demo/projects"
    # CR only: a bare LF makes PSReadLine show a multiline continuation (`>>`).
    assert proc.stdin.writes == [b'cd "C:/Users/demo/projects"\r']


def test_windows_startup_line_keeps_spaces_quoted():
    caps = RemoteCapabilities(home_dir="/C:/Users/demo", platform_kind="windows")
    line = build_interactive_startup_line("/C:/Users/demo/My Projects", caps)
    assert line == 'cd "C:/Users/demo/My Projects"'
    assert to_windows_native_path("/C:/Users/demo/projects") == "C:\\Users\\demo\\projects"
    cmd, label, _cwd = build_interactive_shell_command("/C:/Users/demo/projects", caps)
    assert cmd is None
    assert label == "ssh"


def test_resolve_effective_root_tilde_and_dot_against_home():
    posix_caps = RemoteCapabilities(home_dir="/home/demo", platform_kind="posix")
    assert resolve_effective_root("~", posix_caps) == "/home/demo"
    assert resolve_effective_root("~/", posix_caps) == "/home/demo"
    assert resolve_effective_root(".", posix_caps) == "/home/demo"
    assert resolve_effective_root("", posix_caps) == "/home/demo"
    assert resolve_effective_root("~/proj", posix_caps) == "/home/demo/proj"
    assert resolve_effective_root("./proj", posix_caps) == "/home/demo/proj"
    assert resolve_effective_root("~\\proj", posix_caps) == "/home/demo/proj"
    assert resolve_effective_root("/srv/app", posix_caps) == "/srv/app"


def test_posix_root_keeps_login_quote_command_and_no_startup_line():
    caps = RemoteCapabilities(home_dir="/home/demo", platform_kind="posix")
    conn, proc, pty = _start("/home/demo/My Projects", caps)

    assert len(conn.commands) == 1
    cmd = conn.commands[0]
    assert cmd is not None
    assert "cd '/home/demo/My Projects'" in cmd
    assert "exec" in cmd
    assert pty.shell_name == "ssh-shell"
    assert pty.effective_cwd == "/home/demo/My Projects"
    assert proc.stdin.writes == []
    assert build_interactive_startup_line("/home/demo/My Projects", caps) is None

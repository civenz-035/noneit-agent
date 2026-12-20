"""Interactive remote SSH PTY adapter backed by the shared asyncssh pool."""
import asyncio
import posixpath
import shlex
from typing import Any, Optional, Tuple

from app.workspace.node_mesh import NodeDescriptor
from app.workspace.pool import SSHConnectionPool, get_shared_ssh_pool
from app.workspace.protocol import RemoteCapabilities
from app.workspace.security import (
    to_msys_posix_path,
    to_windows_native_path,
)

READ_CHUNK = 8192


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def resolve_effective_root(root_path: str, caps: RemoteCapabilities) -> str:
    """Resolve ``~`` or ``.`` against the probed remote home directory."""
    root = (root_path or ".").replace("\\", "/")
    if root in ("~", "."):
        return caps.home_dir
    if root.startswith("~/"):
        return posixpath.join(caps.home_dir.rstrip("/"), root[2:])
    return root


def build_interactive_shell_command(
    root_path: str,
    caps: RemoteCapabilities,
) -> Tuple[str, str, str]:
    """Return ``(remote_command, shell_label, effective_cwd)`` for an interactive PTY."""
    effective_cwd = resolve_effective_root(root_path, caps)
    if caps.platform_kind == "windows":
        if caps.posix_shell:
            msys_cwd = to_msys_posix_path(effective_cwd)
            shell_bin = to_windows_native_path(caps.posix_shell)
            inner = f"cd {shlex.quote(msys_cwd)} && exec bash -i"
            cmd = f'"{shell_bin}" -c {shlex.quote(inner)}'
            return cmd, "bash", msys_cwd
        win_cwd = to_windows_native_path(effective_cwd)
        ps_cmd = f"Set-Location -LiteralPath {_ps_quote(win_cwd)}"
        cmd = f"powershell.exe -NoLogo -NoExit -Command {_ps_quote(ps_cmd)}"
        return cmd, "powershell", win_cwd

    cmd = f'cd {shlex.quote(effective_cwd)} && exec "${{SHELL:-/bin/sh}}" -l'
    return cmd, "ssh-shell", effective_cwd


class RemoteSSHPty:
    """Interactive PTY wrapper matching the local terminal interface in workspace_terminal.py.

    Closing this session closes only the SSH process channel and leaves the
    underlying shared ``SSHConnectionPool`` connection alive for reuse.
    """

    def __init__(
        self,
        node: NodeDescriptor,
        root_path: str,
        *,
        pool: Optional[SSHConnectionPool] = None,
        cols: int = 80,
        rows: int = 24,
    ) -> None:
        self._node = node
        self._root_path = root_path
        self._pool = pool if pool is not None else get_shared_ssh_pool()
        self._cols = max(1, min(int(cols or 80), 500))
        self._rows = max(1, min(int(rows or 24), 500))
        self._process: Any = None
        self._caps: Optional[RemoteCapabilities] = None
        self.shell_name: str = "ssh-shell"
        self.effective_cwd: str = root_path
        self.returncode: Optional[int] = None
        self._closed = False

    async def start(self) -> None:
        """Acquire a pooled SSH connection and open an interactive PTY process."""
        conn, caps = await self._pool.get(self._node)
        self._caps = caps
        cmd, shell_label, effective_cwd = build_interactive_shell_command(
            self._root_path, caps
        )
        self.shell_name = shell_label
        self.effective_cwd = effective_cwd

        kwargs: dict[str, Any] = {
            "term_type": "xterm-256color",
            "term_size": (self._cols, self._rows),
            "encoding": None,
        }
        try:
            import asyncssh  # type: ignore[import-not-found]

            kwargs["stderr"] = asyncssh.STDOUT
        except Exception:
            kwargs["stderr"] = -1  # fallback merge stdout/stderr

        self._process = await conn.create_process(cmd, **kwargs)

    async def read(self) -> bytes:
        """Read the next chunk of stdout/stderr bytes from the remote PTY."""
        proc = self._process
        if proc is None or self._closed:
            return b""
        stdout = getattr(proc, "stdout", None)
        if stdout is None:
            return b""
        try:
            data = await stdout.read(READ_CHUNK)
        except (asyncio.CancelledError, EOFError):
            return b""
        except Exception:
            return b""
        if not data:
            self.returncode = int(getattr(proc, "exit_status", 0) or 0)
            return b""
        if isinstance(data, str):
            return data.encode("utf-8", errors="replace")
        return bytes(data)

    async def write(self, data: bytes) -> None:
        """Forward keystroke bytes to the remote PTY stdin."""
        proc = self._process
        if proc is None or self._closed or not data:
            return
        stdin = getattr(proc, "stdin", None)
        if stdin is None:
            return
        try:
            stdin.write(data)
            drain = getattr(stdin, "drain", None)
            if callable(drain):
                await drain()
        except Exception:
            pass

    def resize(self, cols: int, rows: int) -> None:
        """Notify the remote SSH channel of a terminal window resize."""
        self._cols = max(1, min(int(cols or 80), 500))
        self._rows = max(1, min(int(rows or 24), 500))
        proc = self._process
        if proc is None or self._closed:
            return
        changer = getattr(proc, "change_terminal_size", None)
        if callable(changer):
            try:
                changer(self._cols, self._rows)
            except Exception:
                pass

    def pid(self) -> int:
        return 0

    async def close(self) -> None:
        """Close the remote process channel without closing the shared SSH connection."""
        if self._closed:
            return
        self._closed = True
        proc = self._process
        self._process = None
        if proc is None:
            return
        try:
            proc.close()
        except Exception:
            pass
        wait_closed = getattr(proc, "wait_closed", None)
        if callable(wait_closed):
            try:
                await asyncio.wait_for(wait_closed(), timeout=2.0)
            except Exception:
                pass
        status = getattr(proc, "exit_status", None)
        if status is not None:
            try:
                self.returncode = int(status)
            except (TypeError, ValueError):
                pass


__all__ = [
    "RemoteSSHPty",
    "build_interactive_shell_command",
    "resolve_effective_root",
]

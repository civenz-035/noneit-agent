"""Resilient asyncssh connection pool with IP failover and SFTP capability probe."""
import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import re
import socket
from typing import Any, Dict, Optional, Tuple, Union

from app.workspace.node_mesh import NodeDescriptor, default_ssh_config_path
from app.workspace.protocol import PlatformKind, RemoteCapabilities

_WIN_DRIVE_RE = re.compile(r"^/?[A-Za-z]:/")
_MSYS_DRIVE_RE = re.compile(r"^/[A-Za-z]/")
_TERMUX_PREFIX = "/data/data/com.termux"
_WINDOWS_BASH_CANDIDATES = (
    "/C:/Program Files/Git/bin/bash.exe",
    "/C:/Program Files (x86)/Git/bin/bash.exe",
    "/C:/msys64/usr/bin/bash.exe",
)


class SSHWorkspaceError(Exception):
    """Structured SSH connection error with stage information.
    
    Attributes:
        stage: One of ``"connect"``, ``"auth"``, ``"sftp"``, or ``"path"``.
        message: Human-readable error message (no secrets leaked).
        original: The underlying exception (for debugging, not exposed to user).
    """
    
    def __init__(
        self,
        stage: str,
        message: str,
        original: Optional[BaseException] = None,
    ) -> None:
        self.stage = stage
        self.message = message
        self.original = original
        super().__init__(f"[{stage}] {message}")


def _known_hosts_arg() -> Any:
    raw = os.getenv("NONEIT_SSH_KNOWN_HOSTS", "none").strip() or "none"
    lowered = raw.lower()
    if lowered == "none":
        return None
    if lowered == "system":
        return ()  # asyncssh default system known_hosts lookup
    return os.path.expandvars(os.path.expanduser(raw))


def _connect_timeout() -> float:
    raw = os.getenv("NONEIT_SSH_CONNECT_TIMEOUT", "5.0").strip()
    try:
        val = float(raw)
        return val if val > 0 else 5.0
    except ValueError:
        return 5.0


def _import_asyncssh() -> Any:
    import asyncssh  # type: ignore[import-not-found]

    return asyncssh


def _infer_platform(home_dir: str, explicit: Optional[str]) -> PlatformKind:
    if explicit in {"posix", "windows", "android"}:
        return explicit  # type: ignore[return-value]
    norm = (home_dir or "").replace("\\", "/")
    if _WIN_DRIVE_RE.match(norm) or _MSYS_DRIVE_RE.match(norm):
        return "windows"
    if norm.startswith(_TERMUX_PREFIX):
        return "android"
    return "posix"


@dataclass
class _PoolEntry:
    conn: Any
    capabilities: RemoteCapabilities
    connected_host: str


class SSHConnectionPool:
    """Manages persistent ``asyncssh`` connections keyed by canonical endpoint."""

    def __init__(
        self,
        *,
        ssh_config_path: Optional[Path] = None,
        connect_timeout: Optional[float] = None,
    ) -> None:
        self._ssh_config_path = ssh_config_path
        self._connect_timeout = connect_timeout
        self._entries: Dict[Tuple[str, int, str], _PoolEntry] = {}
        self._locks: Dict[Tuple[str, int, str], asyncio.Lock] = {}

    def _entry_key(self, node: NodeDescriptor) -> Tuple[str, int, str]:
        return (node.node_id.lower(), int(node.port or 22), node.user or "")

    def _lock_for(self, key: Tuple[str, int, str]) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    @staticmethod
    def _is_alive(conn: Any) -> bool:
        if conn is None:
            return False
        checker = getattr(conn, "is_closed", None)
        if callable(checker):
            try:
                return not bool(checker())
            except Exception:
                return False
        return True

    def _build_connect_kwargs(self, node: NodeDescriptor, host: str) -> Dict[str, Any]:
        """Build ``asyncssh.connect()`` kwargs with proper SSH config handling.
        
        Expands ``~`` and environment variables in IdentityFile paths.
        Preserves Host alias for proper config file resolution.
        """
        kwargs: Dict[str, Any] = {
            "host": host,
            "port": int(node.port or 22),
            "known_hosts": _known_hosts_arg(),
        }
        if node.user:
            kwargs["username"] = node.user
        if node.key:
            # Expand ~ and environment variables in key path
            key_path = os.path.expandvars(os.path.expanduser(node.key))
            if Path(key_path).is_file():
                kwargs["client_keys"] = [key_path]
        cfg_path = (
            self._ssh_config_path
            if self._ssh_config_path is not None
            else default_ssh_config_path()
        )
        if cfg_path.is_file():
            kwargs["config"] = [str(cfg_path)]
        return kwargs

    async def _connect_with_failover(self, node: NodeDescriptor) -> Tuple[Any, str]:
        """Connect to SSH node with IP failover and structured error handling.
        
        Raises:
            SSHWorkspaceError: With stage information (``connect``, ``auth``).
        """
        asyncssh = _import_asyncssh()
        timeout = (
            self._connect_timeout
            if self._connect_timeout is not None
            else _connect_timeout()
        )

        candidates = []
        if node.host:
            candidates.append(node.host)
        if node.ip and node.ip != node.host:
            candidates.append(node.ip)
        if not candidates:
            candidates.append(node.node_id)

        last_exc: Optional[BaseException] = None
        last_stage: str = "connect"
        
        for idx, host in enumerate(candidates):
            kwargs = self._build_connect_kwargs(node, host)
            try:
                conn = await asyncio.wait_for(
                    asyncssh.connect(**kwargs),
                    timeout=timeout,
                )
                return conn, host
            except (asyncio.TimeoutError, TimeoutError) as exc:
                last_exc = exc
                last_stage = "connect"
                if idx + 1 < len(candidates):
                    continue
                raise SSHWorkspaceError(
                    "connect",
                    f"Connection to '{node.node_id}' timed out after {timeout}s",
                    exc,
                )
            except socket.gaierror as exc:
                last_exc = exc
                last_stage = "connect"
                if idx + 1 < len(candidates):
                    continue
                raise SSHWorkspaceError(
                    "connect",
                    f"DNS resolution failed for '{host}'",
                    exc,
                )
            except OSError as exc:
                last_exc = exc
                last_stage = "connect"
                if idx + 1 < len(candidates):
                    continue
                raise SSHWorkspaceError(
                    "connect",
                    f"Network error connecting to '{host}': {exc}",
                    exc,
                )
            except Exception as exc:
                # Handle asyncssh errors (PermissionDenied, HostKeyNotVerifiable, etc.)
                exc_name = type(exc).__name__
                if "PermissionDenied" in exc_name or "Auth" in exc_name:
                    raise SSHWorkspaceError(
                        "auth",
                        f"Authentication failed for '{node.node_id}'@'{host}'",
                        exc,
                    )
                if "HostKey" in exc_name:
                    raise SSHWorkspaceError(
                        "connect",
                        f"Host key verification failed for '{host}'",
                        exc,
                    )
                if "Disconnect" in exc_name or "Channel" in exc_name:
                    raise SSHWorkspaceError(
                        "connect",
                        f"SSH connection to '{host}' disconnected: {exc}",
                        exc,
                    )
                # Generic asyncssh error
                if "Error" in exc_name or "SSH" in exc_name:
                    raise SSHWorkspaceError(
                        "connect",
                        f"SSH error connecting to '{host}': {exc}",
                        exc,
                    )
                # Unknown error - re-raise as-is for debugging
                if idx + 1 < len(candidates):
                    last_exc = exc
                    last_stage = "connect"
                    continue
                raise

        if last_exc is not None:
            raise SSHWorkspaceError(
                last_stage,
                f"Unable to connect to SSH node '{node.node_id}'",
                last_exc,
            )
        raise ConnectionError(f"Unable to connect to SSH node '{node.node_id}'")

    async def _probe_capabilities(
        self, conn: Any, node: NodeDescriptor
    ) -> RemoteCapabilities:
        """Probe home directory and platform purely over SFTP (no shell banner).
        
        Raises:
            SSHWorkspaceError: With stage ``sftp`` on SFTP failures.
        """
        try:
            async with conn.start_sftp_client() as sftp:
                home_raw = await sftp.realpath(".")
                home_dir = str(home_raw or "/").replace("\\", "/")
                platform_kind = _infer_platform(home_dir, node.platform)
                posix_shell: Optional[str] = None

                if platform_kind == "windows":
                    configured = (
                        node.shell
                        or os.getenv("NONEIT_WIN_POSIX_SHELL", "").strip()
                        or None
                    )
                    if configured:
                        posix_shell = configured
                    else:
                        for candidate in _WINDOWS_BASH_CANDIDATES:
                            try:
                                await sftp.stat(candidate)
                                posix_shell = candidate
                                break
                            except Exception:
                                continue
                else:
                    posix_shell = node.shell

                return RemoteCapabilities(
                    home_dir=home_dir,
                    platform_kind=platform_kind,
                    posix_shell=posix_shell,
                )
        except Exception as exc:
            raise SSHWorkspaceError(
                "sftp",
                f"SFTP capability probe failed for '{node.node_id}'",
                exc,
            )

    async def get(self, node: NodeDescriptor) -> Tuple[Any, RemoteCapabilities]:
        """Return a live ``(connection, RemoteCapabilities)`` pair for *node*."""
        key = self._entry_key(node)
        lock = self._lock_for(key)
        async with lock:
            entry = self._entries.get(key)
            if entry is not None and self._is_alive(entry.conn):
                return entry.conn, entry.capabilities

            conn, used_host = await self._connect_with_failover(node)
            try:
                caps = await self._probe_capabilities(conn, node)
            except Exception:
                try:
                    conn.close()
                except Exception:
                    pass
                raise
            self._entries[key] = _PoolEntry(
                conn=conn,
                capabilities=caps,
                connected_host=used_host,
            )
            return conn, caps

    async def invalidate(self, node: NodeDescriptor) -> None:
        key = self._entry_key(node)
        entry = self._entries.pop(key, None)
        if entry is not None:
            try:
                entry.conn.close()
            except Exception:
                pass

    async def close_all(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            try:
                entry.conn.close()
                wait_closed = getattr(entry.conn, "wait_closed", None)
                if callable(wait_closed):
                    await wait_closed()
            except Exception:
                pass


_default_pool: Optional[SSHConnectionPool] = None


def get_default_pool() -> SSHConnectionPool:
    global _default_pool
    if _default_pool is None:
        _default_pool = SSHConnectionPool()
    return _default_pool


def get_shared_ssh_pool() -> SSHConnectionPool:
    """Return the process-wide shared ``SSHConnectionPool`` singleton."""
    return get_default_pool()


async def close_shared_ssh_pool() -> None:
    """Close and reset the process-wide shared ``SSHConnectionPool``."""
    global _default_pool
    pool = _default_pool
    _default_pool = None
    if pool is not None:
        await pool.close_all()


__all__ = [
    "SSHConnectionPool",
    "SSHWorkspaceError",
    "close_shared_ssh_pool",
    "get_default_pool",
    "get_shared_ssh_pool",
]

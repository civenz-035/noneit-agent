"""Remote SSH workspace backend using SFTP for files and clean shell execution."""
import asyncio
import base64
import posixpath
import shlex
import stat as stat_mod
from typing import Any, List, Optional, Tuple

from app.workspace.node_mesh import NodeDescriptor
from app.workspace.pool import SSHConnectionPool, get_default_pool
from app.workspace.protocol import (
    CommandResult,
    DEFAULT_SHELL_TIMEOUT,
    DirEntry,
    FileStat,
    IGNORED_DIRS,
    QuickBookmark,
    RemoteCapabilities,
    WorkspaceKind,
)
from app.workspace.security import (
    resolve_remote_path,
    to_msys_posix_path,
    to_windows_native_path,
    to_windows_sftp_path,
)

_ANDROID_STORAGE_ROOT = "/storage/emulated/0"


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _windows_encoded_command(ps_script: str) -> str:
    """Run a PowerShell script through ``-EncodedCommand``.

    The base64 UTF-16LE payload contains no quotes or shell metacharacters, so
    it survives cmd.exe, PowerShell and Git-Bash/MSYS2 ``ForceCommand``
    wrappers alike (the Windows OpenSSH default shell differs per port).
    """
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    return (
        "powershell.exe -NoProfile -NoLogo -NonInteractive "
        f"-EncodedCommand {encoded}"
    )


def _windows_bash_script(bash_native: str, inner: str) -> str:
    """PowerShell script writing *inner* to a temp file and running it in bash.

    Avoids passing a POSIX-quoted string through the Windows default shell,
    which does not treat single quotes as quoting characters.
    """
    payload = base64.b64encode(inner.encode("utf-8")).decode("ascii")
    return (
        "$p=[IO.Path]::GetTempFileName();"
        f"$s=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{payload}'));"
        "[IO.File]::WriteAllText($p,$s);"
        f"& {_ps_quote(bash_native)} --norc --noprofile $p;"
        "$c=$LASTEXITCODE;"
        "Remove-Item -LiteralPath $p -ErrorAction SilentlyContinue;"
        "exit $c"
    )


class SSHWorkspaceBackend:
    """Executes file operations over SFTP and commands over SSH exec channels."""

    def __init__(
        self,
        node: NodeDescriptor,
        root_path: str,
        *,
        pool: Optional[SSHConnectionPool] = None,
    ) -> None:
        self._node = node
        self._root = (root_path or ".").replace("\\", "/")
        self._pool = pool or get_default_pool()
        self._cached_caps: Optional[RemoteCapabilities] = None

    @property
    def kind(self) -> WorkspaceKind:
        return "ssh"

    @property
    def node_id(self) -> Optional[str]:
        return self._node.node_id

    @property
    def root_path(self) -> str:
        return self._root

    @property
    def display_uri(self) -> str:
        return f"ssh://{self._node.node_id}:{self._root}"

    @property
    def node(self) -> NodeDescriptor:
        return self._node

    async def _conn_and_caps(self) -> Tuple[Any, RemoteCapabilities]:
        conn, caps = await self._pool.get(self._node)
        self._cached_caps = caps
        return conn, caps

    async def resolve_display_path(self, rel_path: str = ".") -> str:
        """Resolve a relative path to an absolute remote path.
        
        Handles ``""``, ``"."``, ``"~"``, and ``"~/..."`` by resolving via
        the remote home directory from ``RemoteCapabilities``.
        
        Returns the **true remote absolute path** (e.g., ``/home/demo/projects``
        or ``/C:/Users/demo``), never literal ``"~"`` or ``"."``.
        """
        _, caps = await self._conn_and_caps()
        return self._effective_root_with_rel(rel_path, caps)
    
    def _effective_root_with_rel(self, rel_path: str, caps: RemoteCapabilities) -> str:
        """Compute effective absolute path from root + relative path."""
        base = self._effective_root(caps)
        if not rel_path or rel_path == ".":
            return base
        if rel_path == "~":
            return caps.home_dir
        if rel_path.startswith("~/"):
            return posixpath.join(caps.home_dir.rstrip("/"), rel_path[2:])
        # Join to base (already resolved)
        return posixpath.join(base.rstrip("/"), rel_path.lstrip("/"))

    def _effective_root(self, caps: RemoteCapabilities) -> str:
        root = self._root
        if root == "~":
            return caps.home_dir
        if root.startswith("~/"):
            return posixpath.join(caps.home_dir.rstrip("/"), root[2:])
        if root == ".":
            return caps.home_dir
        return root

    def _resolve(
        self,
        rel_path: str,
        caps: RemoteCapabilities,
        *,
        check_sensitive: bool = True,
    ) -> str:
        base = self._effective_root(caps)
        return resolve_remote_path(
            base,
            rel_path,
            platform_kind=caps.platform_kind,
            check_sensitive=check_sensitive,
        )

    @staticmethod
    def _is_missing_err(exc: BaseException) -> bool:
        return isinstance(exc, FileNotFoundError) or exc.__class__.__name__ in {
            "SFTPNoSuchFile",
            "SFTPFailure",
        }

    async def _sftp_mkdirs(self, sftp: Any, remote_dir: str) -> None:
        norm = remote_dir.replace("\\", "/").rstrip("/")
        if not norm or norm == "/":
            return
        try:
            await sftp.stat(norm)
            return
        except Exception:
            pass
        parent = posixpath.dirname(norm)
        if parent and parent != norm and not (len(parent) == 3 and parent.endswith(":")):
            await self._sftp_mkdirs(sftp, parent)
        try:
            await sftp.mkdir(norm)
        except Exception:
            pass

    async def list_bookmarks(self) -> List[QuickBookmark]:
        conn, caps = await self._conn_and_caps()
        home = caps.home_dir.rstrip("/")
        candidates: List[Tuple[str, str]] = [
            ("Projects", f"{home}/projects"),
            ("Home", caps.home_dir),
            ("Desktop", f"{home}/Desktop"),
        ]
        if caps.platform_kind == "android":
            candidates.append(("Storage", _ANDROID_STORAGE_ROOT))
        for label, raw_path in self._node.bookmarks:
            expanded = raw_path
            if expanded == "~":
                expanded = caps.home_dir
            elif expanded.startswith("~/"):
                expanded = f"{home}/{expanded[2:]}"
            candidates.append((label, expanded))

        found: List[QuickBookmark] = []
        seen: set = set()
        async with conn.start_sftp_client() as sftp:
            for label, path in candidates:
                probe = (
                    to_windows_sftp_path(path)
                    if caps.platform_kind == "windows"
                    else path
                )
                if probe in seen:
                    continue
                try:
                    st = await sftp.stat(probe)
                    mode = getattr(st, "permissions", None)
                    if mode is None or stat_mod.S_ISDIR(mode):
                        seen.add(probe)
                        found.append(QuickBookmark(label=label, path=probe))
                except Exception:
                    continue
        return found

    async def stat(self, path: str) -> FileStat:
        conn, caps = await self._conn_and_caps()
        target = self._resolve(path, caps)
        async with conn.start_sftp_client() as sftp:
            try:
                st = await sftp.stat(target)
            except Exception as exc:
                if self._is_missing_err(exc):
                    return FileStat(exists=False)
                raise
        mode = getattr(st, "permissions", None) or 0
        is_dir = bool(stat_mod.S_ISDIR(mode)) if mode else False
        is_file = bool(stat_mod.S_ISREG(mode)) if mode else (not is_dir)
        size = int(getattr(st, "size", 0) or 0) if is_file else 0
        mtime = float(getattr(st, "mtime", 0.0) or 0.0)
        return FileStat(
            exists=True,
            is_dir=is_dir,
            is_file=is_file,
            size=size,
            mtime=mtime,
        )

    async def is_dir(self, path: str) -> bool:
        return (await self.stat(path)).is_dir

    async def list_dir(
        self, path: str = ".", max_entries: int = 100
    ) -> List[DirEntry]:
        conn, caps = await self._conn_and_caps()
        target = self._resolve(path, caps)
        async with conn.start_sftp_client() as sftp:
            try:
                raw_entries = await sftp.readdir(target)
            except Exception as exc:
                if self._is_missing_err(exc):
                    raise FileNotFoundError(f"directory not found: '{path}'") from exc
                raise

        entries: List[DirEntry] = []
        for item in raw_entries:
            name = getattr(item, "filename", "")
            if not name or name in {".", ".."} or name in IGNORED_DIRS:
                continue
            attrs = getattr(item, "attrs", None)
            mode = getattr(attrs, "permissions", None) or 0
            is_directory = bool(stat_mod.S_ISDIR(mode)) if mode else False
            size = 0 if is_directory else int(getattr(attrs, "size", 0) or 0)
            mtime = float(getattr(attrs, "mtime", 0.0) or 0.0)
            entries.append(DirEntry(name=name, is_dir=is_directory, size=size, mtime=mtime))

        entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        return entries[:max_entries]

    async def read_bytes(self, path: str) -> bytes:
        conn, caps = await self._conn_and_caps()
        target = self._resolve(path, caps)
        async with conn.start_sftp_client() as sftp:
            try:
                async with sftp.open(target, "rb") as handle:
                    data = await handle.read()
            except Exception as exc:
                if self._is_missing_err(exc):
                    raise FileNotFoundError(f"file not found: '{path}'") from exc
                raise
        return data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8")

    async def read_text(self, path: str) -> str:
        raw = await self.read_bytes(path)
        return raw.decode("utf-8")

    async def write_bytes(self, path: str, content: bytes) -> None:
        conn, caps = await self._conn_and_caps()
        target = self._resolve(path, caps)
        parent = posixpath.dirname(target)
        async with conn.start_sftp_client() as sftp:
            if parent:
                await self._sftp_mkdirs(sftp, parent)
            async with sftp.open(target, "wb") as handle:
                await handle.write(content)

    async def write_text(
        self, path: str, content: str, *, overwrite: bool = False
    ) -> None:
        if not overwrite:
            existing = await self.stat(path)
            if existing.exists:
                raise FileExistsError(
                    f"file '{path}' already exists and overwrite=False"
                )
        await self.write_bytes(path, content.encode("utf-8"))

    def _build_shell_command(
        self, command: str, resolved_cwd: str, caps: RemoteCapabilities
    ) -> str:
        if caps.platform_kind == "windows":
            if caps.posix_shell:
                msys_cwd = to_msys_posix_path(resolved_cwd)
                inner = f"cd {shlex.quote(msys_cwd)} && {command}"
                shell_bin = to_windows_native_path(caps.posix_shell)
                return _windows_encoded_command(
                    _windows_bash_script(shell_bin, inner)
                )
            win_cwd = to_windows_native_path(resolved_cwd)
            ps_script = f"Set-Location -LiteralPath {_ps_quote(win_cwd)}; {command}"
            return _windows_encoded_command(ps_script)
        return f"cd {shlex.quote(resolved_cwd)} && {command}"

    async def run_command(
        self,
        command: str,
        cwd: Optional[str] = None,
        timeout_sec: int = DEFAULT_SHELL_TIMEOUT,
    ) -> CommandResult:
        conn, caps = await self._conn_and_caps()
        resolved_cwd = self._resolve(cwd or ".", caps, check_sensitive=False)
        remote_cmd = self._build_shell_command(command, resolved_cwd, caps)
        try:
            proc = await asyncio.wait_for(
                conn.run(remote_cmd, check=False),
                timeout=timeout_sec,
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise TimeoutError(
                f"command timed out after {timeout_sec}s: {command}"
            ) from exc

        stdout = str(getattr(proc, "stdout", "") or "").strip()
        stderr = str(getattr(proc, "stderr", "") or "").strip()
        exit_code = int(getattr(proc, "exit_status", 0) or 0)
        return CommandResult(exit_code=exit_code, stdout=stdout, stderr=stderr)

    async def search_text(
        self, pattern: str, path: str = ".", max_matches: int = 50
    ) -> List[str]:
        conn, caps = await self._conn_and_caps()
        target = self._resolve(path, caps, check_sensitive=False)
        root_norm = self._effective_root(caps)
        if caps.platform_kind == "windows":
            root_norm = to_windows_sftp_path(root_norm)
            search_target = to_msys_posix_path(target)
        else:
            search_target = target

        quoted_pat = shlex.quote(pattern)
        quoted_target = shlex.quote(search_target)
        rg_cmd = (
            "rg --line-number --no-heading --color=never "
            "--glob '!.git' --glob '!node_modules' --glob '!.venv' "
            "--glob '!venv' --glob '!__pycache__' --glob '!.pytest_cache' "
            f"-- {quoted_pat} {quoted_target}"
        )
        grep_cmd = (
            "grep -rnI "
            "--exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.venv "
            "--exclude-dir=venv --exclude-dir=__pycache__ --exclude-dir=.pytest_cache "
            f"-- {quoted_pat} {quoted_target}"
        )
        cmd = f"({rg_cmd} || {grep_cmd}) | head -n {int(max_matches)}"
        result = await self.run_command(cmd, cwd=".", timeout_sec=DEFAULT_SHELL_TIMEOUT)
        if not result.stdout:
            return []

        root_prefix = (
            to_msys_posix_path(root_norm).rstrip("/")
            if caps.platform_kind == "windows"
            else root_norm.rstrip("/")
        )
        matches: List[str] = []
        for line in result.stdout.splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            if root_prefix and cleaned.startswith(root_prefix + "/"):
                cleaned = cleaned[len(root_prefix) + 1 :]
            matches.append(cleaned)
            if len(matches) >= max_matches:
                break
        return matches


__all__ = ["SSHWorkspaceBackend"]

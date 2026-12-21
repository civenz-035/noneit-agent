"""Local filesystem and subprocess implementation of WorkspaceBackend."""
import os
from pathlib import Path
import re
from typing import Iterable, List, Optional

from app.tools.process_bridge import CommandTimeout, run_capture
from app.workspace.protocol import (
    CommandResult,
    DEFAULT_SHELL_TIMEOUT,
    DirEntry,
    FileStat,
    IGNORED_DIRS,
    QuickBookmark,
    WorkspaceKind,
)
from app.workspace.security import resolve_local_path


class LocalWorkspaceBackend:
    """Wraps ``pathlib.Path`` and local subprocess execution under a root folder."""

    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        *,
        protected_dirs: Optional[Iterable[Path]] = None,
        node_id: Optional[str] = None,
    ) -> None:
        self._root = (workspace_root or Path.cwd()).resolve()
        self._protected_dirs = [Path(d).resolve() for d in (protected_dirs or [])]
        self._node_id = node_id

    @property
    def kind(self) -> WorkspaceKind:
        return "local"

    @property
    def node_id(self) -> Optional[str]:
        return self._node_id

    @property
    def root_path(self) -> str:
        return str(self._root)

    @property
    def root(self) -> Path:
        return self._root

    @property
    def display_uri(self) -> str:
        return str(self._root)

    def resolve(self, rel_path: str, *, protect: bool = False) -> Path:
        return resolve_local_path(
            self._root,
            rel_path,
            protected_dirs=self._protected_dirs if protect else None,
        )

    async def list_bookmarks(self) -> List[QuickBookmark]:
        home = Path.home()
        candidates = [
            ("Projects", home / "projects"),
            ("Home", home),
            ("Desktop", home / "Desktop"),
        ]
        found: List[QuickBookmark] = []
        seen: set = set()
        for label, path in candidates:
            try:
                if path.is_dir():
                    resolved = str(path.resolve())
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(QuickBookmark(label=label, path=resolved))
            except OSError:
                continue
        return found

    async def stat(self, path: str) -> FileStat:
        target = self.resolve(path)
        if not target.exists():
            return FileStat(exists=False)
        st = target.stat()
        return FileStat(
            exists=True,
            is_dir=target.is_dir(),
            is_file=target.is_file(),
            size=st.st_size if target.is_file() else 0,
            mtime=st.st_mtime,
        )

    async def is_dir(self, path: str) -> bool:
        target = self.resolve(path)
        return target.exists() and target.is_dir()

    async def list_dir(
        self, path: str = ".", max_entries: int = 100
    ) -> List[DirEntry]:
        target = self.resolve(path)
        if not target.exists():
            raise FileNotFoundError(f"directory not found: '{path}'")
        if not target.is_dir():
            raise NotADirectoryError(f"'{path}' is not a directory")

        entries: List[DirEntry] = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name in IGNORED_DIRS:
                continue
            is_directory = item.is_dir()
            try:
                st = item.stat()
            except OSError:
                st = None
            size = 0 if is_directory else (st.st_size if st else 0)
            mtime = st.st_mtime if st else 0.0
            item_count = -1
            if is_directory:
                try:
                    with os.scandir(item) as scan:
                        item_count = sum(1 for _ in scan)
                except OSError:
                    item_count = -1
            entries.append(
                DirEntry(
                    name=item.name,
                    is_dir=is_directory,
                    size=size,
                    mtime=mtime,
                    item_count=item_count,
                )
            )
            if len(entries) >= max_entries:
                break
        return entries

    async def read_text(self, path: str) -> str:
        target = self.resolve(path)
        if not target.exists():
            raise FileNotFoundError(f"file not found: '{path}'")
        if not target.is_file():
            raise IsADirectoryError(f"'{path}' is not a regular file")
        return target.read_text(encoding="utf-8")

    async def read_bytes(self, path: str) -> bytes:
        target = self.resolve(path)
        if not target.exists():
            raise FileNotFoundError(f"file not found: '{path}'")
        if not target.is_file():
            raise IsADirectoryError(f"'{path}' is not a regular file")
        return target.read_bytes()

    async def write_text(
        self, path: str, content: str, *, overwrite: bool = False
    ) -> None:
        target = self.resolve(path, protect=True)
        if target.exists() and not overwrite:
            raise FileExistsError(
                f"file '{path}' already exists and overwrite=False"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    async def write_bytes(self, path: str, content: bytes) -> None:
        target = self.resolve(path, protect=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    async def search_text(
        self, pattern: str, path: str = ".", max_matches: int = 50
    ) -> List[str]:
        root = self.resolve(path)
        if not root.exists():
            raise FileNotFoundError(f"path not found: '{path}'")

        regex = re.compile(pattern)
        files = [root] if root.is_file() else sorted(root.rglob("*"))
        matches: List[str] = []

        for file_path in files:
            if not file_path.is_file():
                continue
            if any(part in IGNORED_DIRS for part in file_path.parts):
                continue
            try:
                text = file_path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue

            rel = file_path.relative_to(self._root).as_posix()
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append(f"{rel}:{line_no}: {line.strip()}")
                    if len(matches) >= max_matches:
                        return matches
        return matches

    async def run_command(
        self,
        command: str,
        cwd: Optional[str] = None,
        timeout_sec: int = DEFAULT_SHELL_TIMEOUT,
    ) -> CommandResult:
        work_dir = self.resolve(cwd or ".")
        if not work_dir.exists() or not work_dir.is_dir():
            raise FileNotFoundError(f"working directory not found: '{cwd or '.'}'")

        try:
            returncode, stdout_b, stderr_b = await run_capture(
                command,
                shell=True,
                cwd=str(work_dir),
                timeout=timeout_sec,
            )
        except CommandTimeout as exc:
            raise TimeoutError(
                f"command timed out after {timeout_sec}s: {command}"
            ) from exc

        return CommandResult(
            exit_code=int(returncode),
            stdout=stdout_b.decode("utf-8", errors="replace").strip(),
            stderr=stderr_b.decode("utf-8", errors="replace").strip(),
        )


__all__ = ["LocalWorkspaceBackend"]

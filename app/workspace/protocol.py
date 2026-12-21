"""Unified WorkspaceBackend contract and shared value objects."""
from dataclasses import dataclass
from typing import List, Literal, Optional, Protocol, runtime_checkable

PlatformKind = Literal["posix", "windows", "android"]
WorkspaceKind = Literal["local", "ssh"]

DEFAULT_MAX_CHARS = 8000
DEFAULT_SHELL_TIMEOUT = 30
IGNORED_DIRS = frozenset(
    {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache"}
)


@dataclass(frozen=True)
class WorkspaceTarget:
    """Declarative binding pointing a session at a local or remote SSH folder."""

    kind: WorkspaceKind
    root: str
    node: Optional[str] = None

    @property
    def display_uri(self) -> str:
        if self.kind == "ssh" and self.node:
            return f"ssh://{self.node}:{self.root}"
        return self.root


@dataclass(frozen=True)
class RemoteCapabilities:
    """Auto-probed capabilities of a connected remote SSH host."""

    home_dir: str
    platform_kind: PlatformKind = "posix"
    posix_shell: Optional[str] = None


@dataclass(frozen=True)
class QuickBookmark:
    """A quick-access directory verified to exist on a workspace host."""

    label: str
    path: str


@dataclass(frozen=True)
class DirEntry:
    """Single directory entry returned by ``list_dir``."""

    name: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0
    # -1 means the count is unknown (e.g. remote listing does not scan children).
    item_count: int = -1


@dataclass(frozen=True)
class FileStat:
    """Minimal metadata returned by ``stat``."""

    exists: bool
    is_dir: bool = False
    is_file: bool = False
    size: int = 0
    mtime: float = 0.0


@dataclass(frozen=True)
class CommandResult:
    """Result of executing a shell command inside a workspace."""

    exit_code: int
    stdout: str
    stderr: str


@runtime_checkable
class WorkspaceBackend(Protocol):
    """Unified async interface implemented by local and SSH workspace backends."""

    @property
    def kind(self) -> WorkspaceKind:
        ...

    @property
    def node_id(self) -> Optional[str]:
        ...

    @property
    def root_path(self) -> str:
        ...

    @property
    def display_uri(self) -> str:
        ...

    async def list_bookmarks(self) -> List[QuickBookmark]:
        ...

    async def stat(self, path: str) -> FileStat:
        ...

    async def is_dir(self, path: str) -> bool:
        ...

    async def list_dir(
        self, path: str = ".", max_entries: int = 100
    ) -> List[DirEntry]:
        ...

    async def read_text(self, path: str) -> str:
        ...

    async def write_text(
        self, path: str, content: str, *, overwrite: bool = False
    ) -> None:
        ...

    async def read_bytes(self, path: str) -> bytes:
        ...

    async def write_bytes(self, path: str, content: bytes) -> None:
        ...

    async def search_text(
        self, pattern: str, path: str = ".", max_matches: int = 50
    ) -> List[str]:
        ...

    async def run_command(
        self,
        command: str,
        cwd: Optional[str] = None,
        timeout_sec: int = DEFAULT_SHELL_TIMEOUT,
    ) -> CommandResult:
        ...


__all__ = [
    "CommandResult",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_SHELL_TIMEOUT",
    "DirEntry",
    "FileStat",
    "IGNORED_DIRS",
    "PlatformKind",
    "QuickBookmark",
    "RemoteCapabilities",
    "WorkspaceBackend",
    "WorkspaceKind",
    "WorkspaceTarget",
]

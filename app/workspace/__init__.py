"""Unified local and Remote-SSH workspace backend package."""
from pathlib import Path
from typing import Iterable, Optional, Union

from app.workspace.local_backend import LocalWorkspaceBackend
from app.workspace.node_mesh import (
    NodeDescriptor,
    NodeMeshResolver,
    default_nodes_dirs,
    default_ssh_config_path,
    expand_posix_defaults,
    local_node_id,
)
from app.workspace.pool import (
    SSHConnectionPool,
    close_shared_ssh_pool,
    get_default_pool,
    get_shared_ssh_pool,
)
from app.workspace.protocol import (
    CommandResult,
    DEFAULT_MAX_CHARS,
    DEFAULT_SHELL_TIMEOUT,
    DirEntry,
    FileStat,
    IGNORED_DIRS,
    PlatformKind,
    QuickBookmark,
    RemoteCapabilities,
    WorkspaceBackend,
    WorkspaceKind,
    WorkspaceTarget,
)
from app.workspace.security import (
    assert_not_sensitive,
    is_sensitive_path,
    resolve_local_path,
    resolve_remote_path,
    to_msys_posix_path,
    to_windows_native_path,
    to_windows_sftp_path,
)
from app.workspace.ssh_backend import SSHWorkspaceBackend


def create_workspace_backend(
    target_or_root: Union[WorkspaceTarget, Path, str],
    *,
    protected_dirs: Optional[Iterable[Path]] = None,
    resolver: Optional[NodeMeshResolver] = None,
    pool: Optional[SSHConnectionPool] = None,
) -> WorkspaceBackend:
    """Create a ``LocalWorkspaceBackend`` or ``SSHWorkspaceBackend`` for *target_or_root*.

    If *target_or_root* is an SSH ``WorkspaceTarget`` whose node resolves to this
    local machine (``is_self``) and its root exists locally, returns a
    ``LocalWorkspaceBackend`` directly to bypass SSH.
    """
    if not isinstance(target_or_root, WorkspaceTarget):
        return LocalWorkspaceBackend(
            Path(target_or_root),
            protected_dirs=protected_dirs,
        )

    if target_or_root.kind == "local":
        return LocalWorkspaceBackend(
            Path(target_or_root.root),
            protected_dirs=protected_dirs,
        )

    mesh = resolver or NodeMeshResolver()
    node_name = (target_or_root.node or "").strip()
    if mesh.is_self(node_name):
        local_candidate = Path(target_or_root.root).expanduser()
        if local_candidate.exists():
            return LocalWorkspaceBackend(
                local_candidate,
                protected_dirs=protected_dirs,
                node_id=mesh.self_id,
            )

    node = mesh.resolve(node_name)
    if node is None:
        if not node_name:
            raise ValueError("SSH WorkspaceTarget requires a non-empty node name")
        node = NodeDescriptor(node_id=node_name.lower(), host=node_name, source="direct")

    return SSHWorkspaceBackend(node, target_or_root.root, pool=pool)


__all__ = [
    "CommandResult",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_SHELL_TIMEOUT",
    "DirEntry",
    "FileStat",
    "IGNORED_DIRS",
    "LocalWorkspaceBackend",
    "NodeDescriptor",
    "NodeMeshResolver",
    "PlatformKind",
    "QuickBookmark",
    "RemoteCapabilities",
    "SSHConnectionPool",
    "SSHWorkspaceBackend",
    "WorkspaceBackend",
    "WorkspaceKind",
    "WorkspaceTarget",
    "assert_not_sensitive",
    "close_shared_ssh_pool",
    "create_workspace_backend",
    "default_nodes_dirs",
    "default_ssh_config_path",
    "expand_posix_defaults",
    "get_default_pool",
    "get_shared_ssh_pool",
    "is_sensitive_path",
    "local_node_id",
    "resolve_local_path",
    "resolve_remote_path",
    "to_msys_posix_path",
    "to_windows_native_path",
    "to_windows_sftp_path",
]

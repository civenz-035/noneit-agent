"""Unified local and Remote-SSH workspace backend package."""
from pathlib import Path
from typing import Iterable, Optional, Union

from app.workspace.local_backend import LocalWorkspaceBackend
from app.workspace.manual_nodes import (
    ManualNodeError,
    ManualNodeStore,
    get_default_manual_store,
)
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
    SSHWorkspaceError,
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
    local machine (``is_self``) **and** does not have distinct SSH properties
    (non-default port, different user, explicit key, different platform, or
    SSH config source pointing to a distinct service like WSL/MSYS2),
    and its root exists locally, returns a ``LocalWorkspaceBackend`` directly
    to bypass SSH.
    
    This prevents silent fallback from SSH aliases on localhost (e.g.,
    WSL sshd on port 2222, Git-Bash tunnels) to the host filesystem.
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
    
    # Resolve the node descriptor to check for distinct SSH properties
    node = mesh.resolve(node_name) if node_name else None
    
    # Only bypass to local if explicitly local AND no distinct SSH properties
    if mesh.is_self(node_name):
        # Additional check: if we have a node descriptor, verify it's truly local
        if node is not None:
            # Has SSH-specific properties -> must use SSH, even if host is localhost
            if mesh._has_distinct_ssh_properties(node):
                # Node has SSH properties; must go through SSH backend
                pass
            else:
                # Truly local, safe to bypass
                local_candidate = Path(target_or_root.root).expanduser()
                if local_candidate.exists():
                    return LocalWorkspaceBackend(
                        local_candidate,
                        protected_dirs=protected_dirs,
                        node_id=mesh.self_id,
                    )
        else:
            # No descriptor, but is_self() returned True -> literal local
            local_candidate = Path(target_or_root.root).expanduser()
            if local_candidate.exists():
                return LocalWorkspaceBackend(
                    local_candidate,
                    protected_dirs=protected_dirs,
                    node_id=mesh.self_id,
                )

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
    "ManualNodeError",
    "ManualNodeStore",
    "NodeDescriptor",
    "NodeMeshResolver",
    "PlatformKind",
    "QuickBookmark",
    "RemoteCapabilities",
    "SSHConnectionPool",
    "SSHWorkspaceBackend",
    "SSHWorkspaceError",
    "WorkspaceBackend",
    "WorkspaceKind",
    "WorkspaceTarget",
    "assert_not_sensitive",
    "close_shared_ssh_pool",
    "create_workspace_backend",
    "default_nodes_dirs",
    "default_manual_store",
    "default_ssh_config_path",
    "expand_posix_defaults",
    "get_default_manual_store",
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

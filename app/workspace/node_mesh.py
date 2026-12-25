"""Generic node descriptor loader and standard ``~/.ssh/config`` discovery.

Never hardcodes node names, usernames, or private IP addresses. Discovers nodes
from:
1. ``*.node.env`` files inside configured directories (``NONEIT_NODES_DIR``,
   ``<repo>/data/nodes``, ``<repo>/nodes``, ``$SSOT_ROOT/bootstrap/nodes``,
   ``$SSOT/bootstrap/nodes``).
2. Non-wildcard ``Host`` entries in ``NONEIT_SSH_CONFIG_PATH`` (default
   ``~/.ssh/config``) when not already defined by a ``*.node.env`` file.

Supports OpenSSH ``Include`` directives with cycle protection. Parsing helpers
live in :mod:`app.workspace.node_discovery`.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from app.workspace.node_discovery import (
    _parse_node_env_file,
    _parse_ssh_config,  # noqa: F401 - used by tests
    default_nodes_dirs,
    default_ssh_config_path,
    expand_posix_defaults,
    local_node_id,
)


@dataclass(frozen=True)
class NodeDescriptor:
    """Generic descriptor for a local or remote SSH node."""

    node_id: str
    host: str = ""
    ip: str = ""
    port: int = 22
    user: str = ""
    key: str = ""
    platform: Optional[str] = None
    shell: Optional[str] = None
    aliases: Tuple[str, ...] = field(default_factory=tuple)
    bookmarks: Tuple[Tuple[str, str], ...] = field(default_factory=tuple)
    role: str = ""
    source: str = "env"  # "env" | "ssh_config"

    @property
    def target_host(self) -> str:
        return self.host or self.ip

    def matches(self, name: str) -> bool:
        needle = (name or "").strip().lower()
        if not needle:
            return False
        if self.node_id.lower() == needle:
            return True
        if self.host and self.host.lower() == needle:
            return True
        return any(alias.lower() == needle for alias in self.aliases)


class NodeMeshResolver:
    """Resolves node names/aliases against ``*.node.env`` and ``~/.ssh/config``."""

    def __init__(
        self,
        nodes_dirs: Optional[List[Path]] = None,
        ssh_config_path: Optional[Path] = None,
        self_node_id: Optional[str] = None,
    ) -> None:
        self._nodes_dirs = nodes_dirs
        self._ssh_config_path = ssh_config_path
        self._self_node_id = self_node_id

    @property
    def self_id(self) -> str:
        return (self._self_node_id or local_node_id()).strip().lower()

    def load_nodes(self) -> Dict[str, NodeDescriptor]:
        dirs = self._nodes_dirs if self._nodes_dirs is not None else default_nodes_dirs()
        nodes: Dict[str, NodeDescriptor] = {}
        alias_index: Dict[str, str] = {}
        endpoint_index: set = set()

        def _endpoint_key(desc: NodeDescriptor) -> Optional[Tuple[str, int, str]]:
            host = desc.target_host.strip().lower()
            if not host:
                return None
            return (host, int(desc.port or 22), desc.user.strip().lower())

        def _register(desc: NodeDescriptor) -> None:
            nodes[desc.node_id] = desc
            alias_index[desc.node_id] = desc.node_id
            for alias in desc.aliases:
                alias_index.setdefault(alias.lower(), desc.node_id)
            ep = _endpoint_key(desc)
            if ep is not None:
                endpoint_index.add(ep)

        # 1. Load manual nodes FIRST (highest priority) for production/default
        # resolution. Custom test/runtime sources stay isolated from global state.
        if self._nodes_dirs is None and self._ssh_config_path is None:
            try:
                from app.workspace.manual_nodes import ManualNodeStore
                store = ManualNodeStore()
                for mn in store.to_node_descriptors():
                    desc = NodeDescriptor(
                        node_id=mn["node_id"],
                        host=mn.get("host", ""),
                        ip="",
                        port=mn.get("port", 22),
                        user=mn.get("user", ""),
                        key=mn.get("key", ""),
                        platform=mn.get("platform"),
                        shell=None,
                        aliases=tuple(),
                        bookmarks=tuple(
                            (bm["label"], bm["path"])
                            for bm in mn.get("bookmarks", [])
                            if bm.get("label") and bm.get("path")
                        ),
                        role=mn.get("role", ""),
                        source="manual",
                    )
                    if desc.node_id not in nodes:
                        _register(desc)
            except Exception:
                pass  # Best effort, manual store may not exist yet

        # 2. Load .node.env files
        for directory in dirs:
            if not directory.is_dir():
                continue
            for env_file in sorted(directory.glob("*.node.env")):
                if not env_file.is_file():
                    continue
                desc = _parse_node_env_file(env_file)
                if desc is None or desc.node_id in nodes:
                    continue
                _register(desc)

        # 3. Load ~/.ssh/config entries (lowest priority)
        ssh_cfg = (
            self._ssh_config_path
            if self._ssh_config_path is not None
            else default_ssh_config_path()
        )
        for desc in _parse_ssh_config(ssh_cfg):
            if desc.node_id in nodes or desc.node_id in alias_index:
                continue
            if desc.host and desc.host.strip().lower() in alias_index:
                continue
            if any(a.lower() in alias_index for a in desc.aliases):
                continue
            ep = _endpoint_key(desc)
            if ep is not None and ep in endpoint_index:
                continue
            _register(desc)

        return nodes

    def list_nodes(self) -> List[NodeDescriptor]:
        return list(self.load_nodes().values())

    def resolve(self, node_name: str) -> Optional[NodeDescriptor]:
        needle = (node_name or "").strip().lower()
        if not needle:
            return None
        nodes = self.load_nodes()
        if needle in nodes:
            return nodes[needle]
        for desc in nodes.values():
            if desc.matches(needle):
                return desc
        return None

    def is_self(self, node_name_or_desc: object) -> bool:
        """Return True if *node_name_or_desc* refers to this local machine.

        Uses strict rules to prevent silent fallback from SSH aliases on
        localhost (e.g., WSL, MSYS2, Git-Bash tunnels on custom ports):
        - Only allows local bypass when ``node_name`` is explicitly ``"local"``,
          ``"localhost"``, ``"127.0.0.1"``, ``"::1"``, or ``self_id``.
        - **Never** bypasses to ``LocalWorkspaceBackend`` when the resolved
          ``NodeDescriptor`` has distinct SSH properties (non-default port,
          non-default user, explicit key, different platform, or source
          ``"ssh_config"`` pointing to a distinct SSH service).
        """
        me = self.self_id
        if not me:
            return False

        # Handle NodeDescriptor directly
        if isinstance(node_name_or_desc, NodeDescriptor):
            desc = node_name_or_desc
            # If descriptor has SSH-specific properties, it's NOT self
            # (even if host matches localhost)
            if self._has_distinct_ssh_properties(desc):
                return False
            return desc.matches(me)

        name = str(node_name_or_desc or "").strip().lower()
        if not name:
            return True

        # Quick check for literal local identifiers
        if name in {"local", "localhost", "127.0.0.1", "::1"}:
            return True
        if name == me:
            return True

        # Resolve the name to check for distinct SSH properties
        desc = self.resolve(name)
        if desc is None:
            # Unknown node - assume it could be remote
            return False

        # Check if this descriptor has SSH properties that differ from local
        if self._has_distinct_ssh_properties(desc):
            return False

        return desc.matches(me)

    def _has_distinct_ssh_properties(self, desc: NodeDescriptor) -> bool:
        """Check if a NodeDescriptor has SSH properties that differ from local.

        Returns True if the descriptor represents a distinct SSH endpoint
        (e.g., localhost on port 2222, WSL sshd, container sshd, etc.)
        """
        if desc.source == "ssh_config":
            # SSH config source indicates explicit remote configuration
            # Check if it's truly local or a distinct SSH daemon
            host = (desc.host or "").strip().lower()
            # Localhost variants
            if host in {"localhost", "127.0.0.1", "::1", ""}:
                # But has non-default SSH port -> distinct SSH daemon
                if desc.port != 22:
                    return True
                # Or explicit user different from current OS user
                current_user = os.getenv("USER") or os.getenv("USERNAME") or ""
                if desc.user and desc.user.lower() != current_user.lower():
                    return True
                # Or explicit key file -> likely different identity
                if desc.key:
                    return True
                # Or explicit platform different from current OS
                if desc.platform and desc.platform != self._detect_local_platform():
                    return True
            return False

        # env source: check for non-local SSH configurations
        host = (desc.host or "").strip().lower()
        ip = (desc.ip or "").strip().lower()

        # Non-localhost host/IP -> definitely remote
        if host and host not in {"localhost", "127.0.0.1", "::1"}:
            return True
        if ip and ip not in {"localhost", "127.0.0.1", "::1"}:
            return True

        # Localhost with non-default port -> distinct SSH daemon (WSL, container, etc.)
        if desc.port != 22:
            return True

        # Localhost with different user
        current_user = os.getenv("USER") or os.getenv("USERNAME") or ""
        if desc.user and desc.user.lower() != current_user.lower():
            return True

        # Explicit key file for local SSH -> distinct identity
        if desc.key:
            return True

        return False

    @staticmethod
    def _detect_local_platform() -> str:
        """Detect the local platform kind for comparison."""
        if os.name == "nt":
            return "windows"
        return "posix"


__all__ = [
    "NodeDescriptor",
    "NodeMeshResolver",
    "default_nodes_dirs",
    "default_ssh_config_path",
    "expand_posix_defaults",
    "local_node_id",
]

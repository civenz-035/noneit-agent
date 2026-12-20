"""Generic node descriptor loader and standard ``~/.ssh/config`` discovery.

Never hardcodes node names, usernames, or private IP addresses. Discovers nodes
from:
1. ``*.node.env`` files inside configured directories (``NONEIT_NODES_DIR``,
   ``<repo>/data/nodes``, ``<repo>/nodes``, ``$SSOT_ROOT/bootstrap/nodes``,
   ``$SSOT/bootstrap/nodes``).
2. Non-wildcard ``Host`` entries in ``NONEIT_SSH_CONFIG_PATH`` (default
   ``~/.ssh/config``) when not already defined by a ``*.node.env`` file.

Supports OpenSSH ``Include`` directives with cycle protection.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import socket
from typing import Dict, List, Optional, Set, Tuple

_EXPORT_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.+?)\s*$")
_VAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")
_VAR_SIMPLE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NODE_FIELD_RE = re.compile(
    r"^NODE_([A-Z0-9_]+)_(HOST|IP|PORT|USER|KEY|PLATFORM|SHELL|ALIASES|BOOKMARKS|ROLE)$"
)
_SSH_HOST_RE = re.compile(r"^\s*Host\s+(.+)$", re.IGNORECASE)
_SSH_KV_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*)\s+(.+)$")
_SSH_INCLUDE_RE = re.compile(r"^\s*Include\s+(.+)$", re.IGNORECASE)

_VALID_PLATFORMS = frozenset({"posix", "windows", "android"})
_REPO_ROOT = Path(__file__).resolve().parents[2]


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


def _strip_quotes(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def expand_posix_defaults(value: str, env_map: Optional[Dict[str, str]] = None) -> str:
    """Expand ``${ENV_VAR:-default}`` and ``${ENV_VAR}`` against os.environ/env_map."""
    lookup: Dict[str, str] = {}
    if env_map:
        lookup.update(env_map)

    def _get(var_name: str) -> str:
        if var_name in os.environ and os.environ[var_name] != "":
            return os.environ[var_name]
        return lookup.get(var_name, "")

    def _replace_default(match: re.Match) -> str:
        var_name, default_val = match.group(1), match.group(2)
        resolved = _get(var_name)
        return resolved if resolved else expand_posix_defaults(default_val, lookup)

    expanded = _VAR_DEFAULT_RE.sub(_replace_default, value)
    expanded = _VAR_SIMPLE_RE.sub(lambda m: _get(m.group(1)), expanded)
    return expanded


def _parse_bookmarks(raw: str) -> Tuple[Tuple[str, str], ...]:
    items: List[Tuple[str, str]] = []
    for chunk in re.split(r"[,;]", raw or ""):
        part = chunk.strip()
        if not part or "=" not in part:
            continue
        label, path = part.split("=", 1)
        label = label.strip()
        path = path.strip()
        if label and path:
            items.append((label, path))
    return tuple(items)


def _parse_aliases(raw: str) -> List[str]:
    out: List[str] = []
    for chunk in (raw or "").split(","):
        alias = chunk.strip().lower()
        if alias and alias not in out:
            out.append(alias)
    return out


def _normalize_platform(raw: str) -> Optional[str]:
    val = (raw or "").strip().lower()
    if val in _VALID_PLATFORMS:
        return val
    return None


def _parse_node_env_file(path: Path) -> Optional[NodeDescriptor]:
    """Parse a single ``*.node.env`` file into a ``NodeDescriptor``."""
    stem = path.name[: -len(".node.env")] if path.name.endswith(".node.env") else path.stem
    node_id = stem.strip().lower()
    if not node_id:
        return None

    env_map: Dict[str, str] = {}
    fields_by_tag: Dict[str, Dict[str, str]] = {}

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _EXPORT_RE.match(stripped)
        if not match:
            continue
        var_name, raw_val = match.group(1), match.group(2)
        val = expand_posix_defaults(_strip_quotes(raw_val), env_map)
        env_map[var_name] = val

        fmatch = _NODE_FIELD_RE.match(var_name)
        if fmatch:
            tag, field_name = fmatch.group(1), fmatch.group(2)
            fields_by_tag.setdefault(tag, {})[field_name] = val

    if not fields_by_tag:
        return None

    expected_tag = re.sub(r"[^A-Z0-9]+", "_", stem.upper()).strip("_")
    chosen_tag = expected_tag if expected_tag in fields_by_tag else next(iter(fields_by_tag))
    fields = fields_by_tag[chosen_tag]

    aliases = _parse_aliases(fields.get("ALIASES", ""))
    tag_alias = chosen_tag.lower().replace("_", "-")
    tag_raw = chosen_tag.lower()
    for candidate in (tag_raw, tag_alias):
        if candidate and candidate != node_id and candidate not in aliases:
            aliases.append(candidate)

    port_raw = fields.get("PORT", "22").strip()
    try:
        port = int(port_raw) if port_raw else 22
    except ValueError:
        port = 22

    host = fields.get("HOST", "").strip()
    ip = fields.get("IP", "").strip()
    user = fields.get("USER", "").strip()
    if not (host or ip):
        return None

    return NodeDescriptor(
        node_id=node_id,
        host=host,
        ip=ip,
        port=port,
        user=user,
        key=fields.get("KEY", "").strip(),
        platform=_normalize_platform(fields.get("PLATFORM", "")),
        shell=fields.get("SHELL", "").strip() or None,
        aliases=tuple(aliases),
        bookmarks=_parse_bookmarks(fields.get("BOOKMARKS", "")),
        role=fields.get("ROLE", "").strip(),
        source="env",
    )


def _parse_ssh_config(path: Path) -> List[NodeDescriptor]:
    """Discover non-wildcard ``Host`` entries from a standard OpenSSH config file.
    
    Supports ``Include`` directives (relative to ``~/.ssh/`` and glob patterns)
    with cycle protection.
    """
    return _parse_ssh_config_with_includes(path, set())


def _parse_ssh_config_with_includes(path: Path, visited: Set[str]) -> List[NodeDescriptor]:
    """Recursive helper for ``_parse_ssh_config`` with cycle detection."""
    if not path.is_file():
        return []

    # Cycle protection: canonicalize path
    try:
        canon = str(path.resolve())
    except OSError:
        canon = str(path)
    if canon in visited:
        return []
    visited.add(canon)

    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    # Determine SSH directory (for relative Include resolution)
    ssh_dir = path.parent if path.name == "config" else Path.home() / ".ssh"
    
    # Collect descriptors from included files first
    all_descriptors: List[NodeDescriptor] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        inc_match = _SSH_INCLUDE_RE.match(line)
        if inc_match:
            include_arg = _strip_quotes(inc_match.group(1).strip())
            included = _process_include_directive(include_arg, ssh_dir, visited)
            all_descriptors.extend(included)

    # Now parse Host blocks from this file
    blocks: List[Tuple[List[str], Dict[str, str]]] = []
    cur_patterns: Optional[List[str]] = None
    cur_opts: Dict[str, str] = {}

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.lower().startswith("match "):
            if cur_patterns is not None:
                blocks.append((cur_patterns, cur_opts))
            cur_patterns = None
            cur_opts = {}
            continue
        hmatch = _SSH_HOST_RE.match(line)
        if hmatch:
            if cur_patterns is not None:
                blocks.append((cur_patterns, cur_opts))
            cur_patterns = [p for p in hmatch.group(1).split() if p]
            cur_opts = {}
            continue
        if cur_patterns is None:
            continue
        kvmatch = _SSH_KV_RE.match(line)
        if kvmatch:
            key = kvmatch.group(1).lower()
            val = _strip_quotes(kvmatch.group(2))
            cur_opts.setdefault(key, val)

    if cur_patterns is not None:
        blocks.append((cur_patterns, cur_opts))

    for patterns, opts in blocks:
        concrete = [
            p for p in patterns
            if not any(ch in p for ch in ("*", "?", "!"))
        ]
        if not concrete:
            continue
        primary = concrete[0].strip()
        extra_aliases = tuple(
            a.strip().lower() for a in concrete[1:] if a.strip()
        )
        port_raw = opts.get("port", "22").strip()
        try:
            port = int(port_raw) if port_raw else 22
        except ValueError:
            port = 22
        hostname = opts.get("hostname", primary).strip()
        user = opts.get("user", "").strip()
        key = opts.get("identityfile", "").strip()
        all_descriptors.append(
            NodeDescriptor(
                node_id=primary.lower(),
                host=hostname,
                ip="",
                port=port,
                user=user,
                key=key,
                aliases=extra_aliases,
                source="ssh_config",
            )
        )
    return all_descriptors


def _process_include_directive(
    include_arg: str, ssh_dir: Path, visited: Set[str]
) -> List[NodeDescriptor]:
    """Process an ``Include`` directive and return discovered descriptors.
    
    Supports:
    - Relative paths (relative to ``~/.ssh/``)
    - Absolute paths
    - Glob patterns (e.g., ``config.d/*``)
    """
    # Expand ~ and environment variables
    expanded = os.path.expandvars(os.path.expanduser(include_arg))
    
    # Determine if path is relative or absolute
    include_path = Path(expanded)
    if not include_path.is_absolute():
        include_path = ssh_dir / include_path
    
    # Handle glob patterns
    if "*" in include_arg or "?" in include_arg:
        try:
            parent_dir = include_path.parent
            pattern = include_path.name
            matched_files = sorted(parent_dir.glob(pattern))
        except OSError:
            return []
    else:
        matched_files = [include_path]
    
    all_descriptors: List[NodeDescriptor] = []
    for matched_path in matched_files:
        if matched_path.is_file():
            all_descriptors.extend(_parse_ssh_config_with_includes(matched_path, visited))
    
    return all_descriptors


def _split_dir_list(raw: str) -> List[Path]:
    parts: List[str] = []
    for chunk in raw.split(os.pathsep):
        for sub in chunk.split(","):
            val = sub.strip()
            if val:
                parts.append(val)
    return [Path(os.path.expandvars(os.path.expanduser(p))) for p in parts]


def default_nodes_dirs() -> List[Path]:
    """Return ordered candidate directories scanned for ``*.node.env`` files."""
    dirs: List[Path] = []
    env_dirs = os.getenv("NONEIT_NODES_DIR", "").strip()
    if env_dirs:
        dirs.extend(_split_dir_list(env_dirs))
    dirs.append(_REPO_ROOT / "data" / "nodes")
    dirs.append(_REPO_ROOT / "nodes")
    for env_name in ("SSOT_ROOT", "SSOT"):
        val = os.getenv(env_name, "").strip()
        if val:
            dirs.append(Path(os.path.expandvars(os.path.expanduser(val))) / "bootstrap" / "nodes")

    seen: set = set()
    unique: List[Path] = []
    for d in dirs:
        try:
            key = str(d.resolve())
        except OSError:
            key = str(d)
        if key not in seen:
            seen.add(key)
            unique.append(d)
    return unique


def default_ssh_config_path() -> Path:
    raw = os.getenv("NONEIT_SSH_CONFIG_PATH", "~/.ssh/config").strip() or "~/.ssh/config"
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def local_node_id() -> str:
    """Resolve the canonical identifier of this host."""
    raw = (
        os.getenv("NONEIT_NODE_ID")
        or os.getenv("SSOT_NODE_ID")
        or socket.gethostname()
        or "localhost"
    )
    return raw.strip().lower()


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

        # 1. Load manual nodes FIRST (highest priority)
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

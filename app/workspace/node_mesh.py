"""Generic node descriptor loader and standard ``~/.ssh/config`` discovery.

Never hardcodes node names, usernames, or private IP addresses. Discovers nodes
from:
1. ``*.node.env`` files inside configured directories (``NONEIT_NODES_DIR``,
   ``<repo>/data/nodes``, ``<repo>/nodes``, ``$SSOT_ROOT/bootstrap/nodes``,
   ``$SSOT/bootstrap/nodes``).
2. Non-wildcard ``Host`` entries in ``NONEIT_SSH_CONFIG_PATH`` (default
   ``~/.ssh/config``) when not already defined by a ``*.node.env`` file.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import socket
from typing import Dict, List, Optional, Tuple

_EXPORT_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.+?)\s*$")
_VAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")
_VAR_SIMPLE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NODE_FIELD_RE = re.compile(
    r"^NODE_([A-Z0-9_]+)_(HOST|IP|PORT|USER|KEY|PLATFORM|SHELL|ALIASES|BOOKMARKS|ROLE)$"
)
_SSH_HOST_RE = re.compile(r"^\s*Host\s+(.+)$", re.IGNORECASE)
_SSH_KV_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*)\s+(.+)$")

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
    """Discover non-wildcard ``Host`` entries from a standard OpenSSH config file."""
    if not path.is_file():
        return []

    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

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

    descriptors: List[NodeDescriptor] = []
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
        descriptors.append(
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
    return descriptors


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
        """Return True if *node_name_or_desc* refers to this local machine."""
        me = self.self_id
        if not me:
            return False
        if isinstance(node_name_or_desc, NodeDescriptor):
            return node_name_or_desc.matches(me)
        name = str(node_name_or_desc or "").strip().lower()
        if not name:
            return True
        if name == me or name in {"localhost", "local", "127.0.0.1", "::1"}:
            return True
        desc = self.resolve(name)
        if desc is not None:
            return desc.matches(me)
        return False


__all__ = [
    "NodeDescriptor",
    "NodeMeshResolver",
    "default_nodes_dirs",
    "default_ssh_config_path",
    "expand_posix_defaults",
    "local_node_id",
]

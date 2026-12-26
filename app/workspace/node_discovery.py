"""Parsing and discovery helpers for ``*.node.env`` files and ``~/.ssh/config``.

Used by :mod:`app.workspace.node_mesh`; descriptors are constructed through
the ``NodeDescriptor`` type defined there.
"""
import os
from pathlib import Path
import re
import socket
from typing import Dict, List, Optional, Set, Tuple

from app.config import expand_path_vars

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


def _descriptor(*args, **kwargs):
    from app.workspace.node_mesh import NodeDescriptor

    return NodeDescriptor(*args, **kwargs)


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


def _parse_node_env_file(path: Path):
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

    return _descriptor(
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


def _parse_ssh_config(path: Path) -> List[object]:
    """Discover non-wildcard ``Host`` entries from a standard OpenSSH config file.

    Supports ``Include`` directives (relative to ``~/.ssh/`` and glob patterns)
    with cycle protection.
    """
    return _parse_ssh_config_with_includes(path, set())


def _parse_ssh_config_with_includes(path: Path, visited: Set[str]) -> List[object]:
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
    all_descriptors: List[object] = []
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
            _descriptor(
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
) -> List[object]:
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

    all_descriptors: List[object] = []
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
    return [Path(expand_path_vars(p)) for p in parts]


def default_nodes_dirs() -> List[Path]:
    """Return ordered candidate directories scanned for ``*.node.env`` files."""
    dirs: List[Path] = []
    for env_name in ("NONEIT_NODES_DIR", "SSOT_NODES_DIR"):
        env_dirs = os.getenv(env_name, "").strip()
        if env_dirs:
            dirs.extend(_split_dir_list(env_dirs))
    dirs.append(_REPO_ROOT / "data" / "nodes")
    dirs.append(_REPO_ROOT / "nodes")
    dirs.append(_REPO_ROOT)
    for env_name in ("SSOT_ROOT", "SSOT"):
        val = os.getenv(env_name, "").strip()
        if val:
            dirs.append(Path(expand_path_vars(val)) / "bootstrap" / "nodes")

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
    return Path(expand_path_vars(raw))


def local_node_id() -> str:
    """Resolve the canonical identifier of this host."""
    raw = (
        os.getenv("NONEIT_NODE_ID")
        or os.getenv("SSOT_NODE_ID")
        or socket.gethostname()
        or "localhost"
    )
    return raw.strip().lower()

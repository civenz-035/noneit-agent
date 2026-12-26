"""Shared workspace target parsing, session backend resolution, and prompt context."""
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.config import get_settings
from app.workspace import (
    LocalWorkspaceBackend,
    NodeMeshResolver,
    SSHConnectionPool,
    WorkspaceBackend,
    WorkspaceTarget,
    create_workspace_backend,
    get_shared_ssh_pool,
)


def target_from_dict(data: Dict[str, Any]) -> WorkspaceTarget:
    """Build a ``WorkspaceTarget`` from a persisted dict."""
    kind = str(data.get("kind") or "local").strip().lower()
    if kind not in ("local", "ssh"):
        raise ValueError(f"Unsupported workspace kind: {kind}")
    root = str(data.get("root") or "").strip()
    if not root:
        raise ValueError("Workspace root must be non-empty")
    node = str(data.get("node") or "").strip() or None
    if kind == "ssh" and not node:
        raise ValueError("SSH workspace requires a node name")
    return WorkspaceTarget(kind=kind, root=root, node=node)  # type: ignore[arg-type]


def workspace_payload(
    target: WorkspaceTarget,
    *,
    is_default: bool = False,
    backend: Optional[WorkspaceBackend] = None,
) -> Dict[str, Any]:
    """Serialize a ``WorkspaceTarget`` (and optional resolved backend) for API JSON."""
    display_uri = backend.display_uri if backend is not None else target.display_uri
    root_path = backend.root_path if backend is not None else target.root
    node_id = backend.node_id if backend is not None else target.node
    kind = backend.kind if backend is not None else target.kind
    return {
        "kind": kind,
        "node": node_id,
        "root": root_path,
        "display_uri": display_uri,
        "is_default": is_default,
    }


def parse_target_spec(
    raw: Optional[str],
    *,
    default_root: Optional[str] = None,
) -> Optional[WorkspaceTarget]:
    """Parse an ad-hoc target query parameter.

    Accepted forms:
    - ``"local"`` -> local home / default root
    - ``"ssh:<node_id>"`` -> SSH node at ``default_root`` (or ``"~"``)
    - ``"ssh://<node_id>:<root>"`` -> SSH node at explicit ``<root>``
    """
    spec = (raw or "").strip()
    if not spec:
        return None
    if spec.lower() == "local":
        root = default_root or str(Path.home().resolve())
        return WorkspaceTarget(kind="local", root=root, node=None)
    if spec.lower().startswith("ssh://"):
        rest = spec[6:]
        if ":" in rest:
            node_name, root_part = rest.split(":", 1)
        else:
            node_name, root_part = rest, ""
        node_name = node_name.strip()
        if not node_name:
            raise ValueError("SSH target must include a node name")
        root = (default_root or root_part or "~").strip() or "~"
        return WorkspaceTarget(kind="ssh", root=root, node=node_name)
    if spec.lower().startswith("ssh:"):
        node_name = spec[4:].strip()
        if not node_name:
            raise ValueError("SSH target must include a node name")
        root = (default_root or "~").strip() or "~"
        return WorkspaceTarget(kind="ssh", root=root, node=node_name)
    raise ValueError(
        f"Invalid target '{spec}'. Expected 'local', 'ssh:<node>', or 'ssh://<node>:<root>'."
    )


def resolve_session_backend(
    session_id: Optional[str] = None,
    *,
    session_store: Optional[Any] = None,
    target_spec: Optional[str] = None,
    root_override: Optional[str] = None,
    resolver: Optional[NodeMeshResolver] = None,
    pool: Optional[SSHConnectionPool] = None,
) -> Tuple[WorkspaceBackend, WorkspaceTarget, bool]:
    """Resolve ``(backend, target, is_default)`` with strict priority order:

    1. Explicit ``target_spec`` (used by the folder picker before saving a binding)
    2. Bound workspace saved on ``session_id`` in ``session_settings``
    3. Global ``settings.workspace_root`` (``is_default=True``)
    """
    shared_pool = pool if pool is not None else get_shared_ssh_pool()
    mesh = resolver if resolver is not None else NodeMeshResolver()

    parsed = parse_target_spec(target_spec, default_root=root_override)
    if parsed is not None:
        backend = create_workspace_backend(parsed, resolver=mesh, pool=shared_pool)
        return backend, parsed, False

    if session_id:
        store = session_store
        if store is None:
            from app.memory import SQLiteSessionStore

            store = SQLiteSessionStore()
        bound = store.get_session_workspace(session_id)
        if bound is not None:
            target = target_from_dict(bound)
            if target.kind == "ssh" and mesh.resolve(target.node or "") is None:
                from app.workspace.node_discovery import (
                    default_nodes_dirs,
                    default_ssh_config_path,
                )

                checked = ", ".join(str(d) for d in default_nodes_dirs())
                raise ValueError(
                    f"SSH node '{target.node}' bound to session '{session_id}' is not in "
                    f"the node mesh. Add {target.node}.node.env to a directory in "
                    f"NONEIT_NODES_DIR (checked: {checked}) or define a Host entry in "
                    f"{default_ssh_config_path()}, then reload."
                )
            backend = create_workspace_backend(target, resolver=mesh, pool=shared_pool)
            return backend, target, False

    default_root = str(get_settings().workspace_root.resolve())
    default_target = WorkspaceTarget(kind="local", root=default_root, node=None)
    return LocalWorkspaceBackend(Path(default_root)), default_target, True


def build_workspace_context_note(
    backend: WorkspaceBackend,
    base_context: str = "",
) -> str:
    """Append concise workspace binding guidance to the agent's runtime context.

    Idempotent: if *base_context* already carries a previous ``Active Workspace``
    note (for example from a paused approval payload), it is replaced rather
    than duplicated.
    """
    parts = []
    cleaned = (base_context or "").strip()
    marker = "\n\nActive Workspace:"
    if cleaned.startswith("Active Workspace:"):
        cleaned = ""
    elif marker in cleaned:
        cleaned = cleaned.split(marker, 1)[0].strip()
    if cleaned:
        parts.append(cleaned)

    if backend.kind == "ssh":
        note = (
            f"Active Workspace: {backend.display_uri} (SSH node: {backend.node_id}; "
            f"remote root: {backend.root_path}).\n"
            f"This workspace is on SSH node '{backend.node_id}', separate from the local "
            f"machine running the agent. When asked where you are or which workspace is "
            f"active, quote this exact Active Workspace line (node and root) — never "
            f"substitute the local host's home directory and never infer the location "
            f"from earlier conversation turns.\n"
            f"Your standard file, edit, search, and `run_command` tools are already "
            f"directly connected to this workspace ({backend.display_uri}). "
            f"Use them directly—do NOT wrap commands in `ssh` or use `remote_*` tools "
            f"for files inside this workspace."
        )
    else:
        note = (
            f"Active Workspace: {backend.display_uri} (local root: {backend.root_path}).\n"
            f"When asked where you are or which workspace is active, quote this exact "
            f"Active Workspace line and root — never infer the location from earlier "
            f"conversation turns.\n"
            f"Your standard file, edit, search, and `run_command` tools operate directly "
            f"inside this folder."
        )
    parts.append(note)
    return "\n\n".join(parts)


def resolve_session_workspace_context(
    session_id: Optional[str] = None,
    *,
    base_context: str = "",
    session_store: Optional[Any] = None,
    pool: Optional[SSHConnectionPool] = None,
) -> Tuple[WorkspaceBackend, str]:
    """Resolve a session's workspace backend and the matching prompt note.

    Every agent execution path (web shared turns, approvals, channels, jobs)
    must use this so a session's bound folder/node is honored by its tools and
    described to the model.
    """
    backend, _target, _is_default = resolve_session_backend(
        session_id=session_id,
        session_store=session_store,
        pool=pool,
    )
    return backend, build_workspace_context_note(backend, base_context)


__all__ = [
    "build_workspace_context_note",
    "parse_target_spec",
    "resolve_session_backend",
    "resolve_session_workspace_context",
    "target_from_dict",
    "workspace_payload",
]

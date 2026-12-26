"""Preview project candidates inside a workspace.

The Preview tab targets the workspace root by default, or an app subfolder
such as ``frontend/`` when the workspace is a monorepo. Filesystem probing is
kept here so HTTP routes and selection persistence stay small.
"""
import json
import posixpath
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.workspace.preview_detect import (
    HEAVY_DIRS,
    _STATIC_MIME,
    detect_unstarted,
    find_static_index,
    rewrite_root_urls,
)

PROJECT_SCAN_DEPTH = 2
PROJECT_SCAN_LIMIT = 200
_PROJECT_SCAN_SKIP = HEAVY_DIRS | {
    "dist", "build", ".next", "coverage", "logs", "tmp", "data",
}


def normalize_project(root: Path, project: str) -> str:
    """Validate a workspace-relative project folder; ``.`` means the root."""
    raw = (project or ".").strip().replace("\\", "/")
    if not raw or raw == ".":
        return "."
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError("project path must be relative to the workspace")
    root = root.resolve()
    candidate = (root / raw).resolve()
    try:
        rel = candidate.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("project path must stay inside the workspace") from exc
    if not candidate.is_dir():
        raise ValueError(f"project folder not found: {raw}")
    return rel or "."


def project_directory(root: Path, project: str) -> Path:
    """Resolve a validated project path to an absolute directory under root."""
    rel = normalize_project(root, project)
    root = root.resolve()
    return root if rel == "." else (root / rel).resolve()


def describe_project(directory: Path) -> Optional[Dict[str, Any]]:
    """Describe a folder when it directly looks like a previewable app."""
    if not directory.is_dir():
        return None
    unstarted = detect_unstarted(directory, "127.0.0.1")
    static = find_static_index(directory)
    if not unstarted and not static:
        return None
    if static:
        return {
            "kind": "static",
            "framework": "static",
            "status": "static",
            "entry": static.relative_to(directory).as_posix(),
            "has_app": True,
        }
    return {
        "kind": unstarted.get("kind"),
        "framework": unstarted.get("framework"),
        "status": "unstarted",
        "entry": unstarted.get("entry"),
        "command": unstarted.get("command"),
        "has_app": True,
    }


def list_preview_projects(
    root: Path,
    *,
    max_depth: int = PROJECT_SCAN_DEPTH,
    limit: int = PROJECT_SCAN_LIMIT,
) -> List[Dict[str, Any]]:
    """List the workspace root plus detected app projects inside it.

    The root is always first. Once a folder is recognised as an app its
    children are not scanned, so internal folders like ``app/`` or ``web/``
    are not offered as separate projects.
    """
    root = root.resolve()
    root_desc = describe_project(root)
    projects: List[Dict[str, Any]] = [_entry(".", root, root_desc)]
    if root_desc:
        return projects

    queue: List[tuple] = []
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return projects
    for child in children:
        if _skip_dir(child):
            continue
        queue.append((child.name, child.resolve(), 1))

    scanned = 0
    while queue and scanned < limit:
        rel, directory, depth = queue.pop(0)
        scanned += 1
        desc = describe_project(directory)
        if desc:
            projects.append(_entry(rel, directory, desc))
            continue
        if depth >= max_depth:
            continue
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in entries:
            if _skip_dir(child):
                continue
            queue.append((f"{rel}/{child.name}", child.resolve(), depth + 1))
    return projects


def _skip_dir(path: Path) -> bool:
    if path.name in _PROJECT_SCAN_SKIP or path.name.startswith("."):
        return True
    try:
        return not path.is_dir()
    except OSError:
        return True


def _entry(rel: str, directory: Path, desc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "path": rel,
        "name": directory.name,
        "label": directory.name if rel == "." else rel,
        "has_app": bool(desc),
    }
    if desc:
        entry.update(desc)
    else:
        entry.update({"kind": "empty", "framework": None, "status": "empty"})
    return entry


# --- Backend-based (local or SSH) probing -----------------------------------

_STATIC_INDEX_NAMES = ("index.html", "index.htm")


def backend_workspace_key(backend: Any) -> str:
    """Stable store key for a workspace backend (absolute path or ssh:// URI)."""
    if getattr(backend, "kind", "local") == "local":
        return str(Path(backend.root_path).resolve())
    return str(backend.display_uri)


def backend_app_root(backend: Any, rel: str) -> str:
    root = backend_workspace_key(backend)
    if not rel or rel == ".":
        return root
    return root.rstrip("/") + "/" + rel.strip("/")


def _join_rel(rel: str, name: str) -> str:
    return name if rel in ("", ".") else f"{rel}/{name}"


async def normalize_project_backend(backend: Any, project: str) -> str:
    """Validate a workspace-relative project folder through a backend."""
    raw = (project or ".").strip().replace("\\", "/")
    if not raw or raw == ".":
        return "."
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError("project path must be relative to the workspace")
    norm = posixpath.normpath(raw)
    if norm == ".." or norm.startswith("../") or norm.startswith("/"):
        raise ValueError("project path must stay inside the workspace")
    if not await backend.is_dir(norm):
        raise ValueError(f"project folder not found: {raw}")
    return norm


async def describe_project_backend(backend: Any, rel: str) -> Optional[Dict[str, Any]]:
    """Detect a static or Node app folder using only backend file calls."""
    try:
        entries = await backend.list_dir(rel or ".", max_entries=300)
    except Exception:
        return None
    files = {e.name for e in entries if not e.is_dir}
    for name in _STATIC_INDEX_NAMES:
        if name in files:
            return {
                "kind": "static",
                "framework": "static",
                "status": "static",
                "entry": name,
                "has_app": True,
            }
    if "package.json" in files:
        command = None
        framework = "node"
        try:
            raw = await backend.read_bytes(_join_rel(rel, "package.json"))
            pkg = json.loads(raw.decode("utf-8", errors="replace"))
            scripts = pkg.get("scripts") or {}
            deps = {
                **(pkg.get("dependencies") or {}),
                **(pkg.get("devDependencies") or {}),
            }
            if "dev" in scripts:
                command = "npm run dev"
            elif "start" in scripts:
                command = "npm start"
            if "next" in deps:
                framework = "next"
            elif "vite" in deps:
                framework = "vite"
        except Exception:
            pass
        return {
            "kind": "node",
            "framework": framework,
            "status": "unstarted",
            "entry": None,
            "command": command,
            "has_app": True,
        }
    return None


async def list_preview_projects_backend(
    backend: Any,
    *,
    max_depth: int = PROJECT_SCAN_DEPTH,
    limit: int = PROJECT_SCAN_LIMIT,
) -> List[Dict[str, Any]]:
    """Backend version of :func:`list_preview_projects` (works over SSH)."""
    root_name = Path(backend.root_path.rstrip("/") or "/").name or backend.root_path
    root_desc = await describe_project_backend(backend, ".")
    projects = [_backend_entry(".", root_name, root_desc)]
    if root_desc:
        return projects

    try:
        children = await backend.list_dir(".", max_entries=300)
    except Exception:
        return projects
    queue: List[tuple] = []
    for child in sorted(children, key=lambda e: e.name.lower()):
        if not child.is_dir or child.name.startswith(".") or child.name in _PROJECT_SCAN_SKIP:
            continue
        queue.append((child.name, 1))

    scanned = 0
    while queue and scanned < limit:
        rel, depth = queue.pop(0)
        scanned += 1
        desc = await describe_project_backend(backend, rel)
        if desc:
            projects.append(_backend_entry(rel, rel.rsplit("/", 1)[-1], desc))
            continue
        if depth >= max_depth:
            continue
        try:
            entries = await backend.list_dir(rel, max_entries=300)
        except Exception:
            continue
        for child in sorted(entries, key=lambda e: e.name.lower()):
            if not child.is_dir or child.name.startswith(".") or child.name in _PROJECT_SCAN_SKIP:
                continue
            queue.append((f"{rel}/{child.name}", depth + 1))
    return projects


def _backend_entry(
    rel: str, name: str, desc: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "path": rel,
        "name": name,
        "label": name if rel == "." else rel,
        "has_app": bool(desc),
    }
    if desc:
        entry.update(desc)
    else:
        entry.update({"kind": "empty", "framework": None, "status": "empty"})
    return entry


async def discover_over_backend(
    backend: Any,
    payload: Dict[str, Any],
    *,
    override: Optional[Dict[str, Any]] = None,
    url_for: Any = None,
) -> Dict[str, Any]:
    """Preview discovery for an SSH workspace, reading only through the backend."""
    key = payload["workspace_root"]
    project = payload["selected"]
    app_root_str = payload["app_root"]
    display_name = (
        project.rstrip("/").rsplit("/", 1)[-1]
        if project != "."
        else Path(backend.root_path.rstrip("/") or "/").name
        or backend.node_id
        or "workspace"
    )
    base = {
        "workspace_root": key,
        "app_root": app_root_str,
        "project": project,
        "project_explicit": payload["explicit"],
        "autostart": False,
        "projects": payload["projects"],
    }
    overrides = override or {}
    pushed = overrides.get(app_root_str) or overrides.get(key)
    if pushed:
        entry = dict(pushed)
        if entry.get("path") and url_for is not None:
            entry["url"] = url_for(key, entry["path"])
        return {
            **base,
            "tier": 0,
            "status": "static" if entry.get("path") else "running",
            "app": entry,
            "updated_at": entry.get("updated_at"),
        }
    desc = await describe_project_backend(backend, project)
    if desc and desc.get("status") == "static" and desc.get("entry"):
        full_rel = desc["entry"] if project == "." else f"{project}/{desc['entry']}"
        return {
            **base,
            "tier": 2,
            "status": "static",
            "app": {
                "name": display_name,
                "path": full_rel,
                "url": url_for(key, full_rel) if url_for is not None else "",
            },
        }
    if desc:
        return {
            **base,
            "tier": 3,
            "status": "unstarted",
            "app": {**desc, "name": display_name, "project": project},
        }
    return {**base, "tier": 0, "status": "empty", "app": None}


async def load_static_file_backend(
    backend: Any, file_path: str, prefix_base: str
) -> Tuple[Any, str]:
    """Read a static preview file through a backend (``(content, media_type)``)."""
    rel = file_path.replace("\\", "/").lstrip("/")
    norm = posixpath.normpath(rel) if rel else ""
    if not norm or norm in (".", "..") or norm.startswith("../") or norm.startswith("/"):
        raise ValueError("path must stay inside the workspace")
    try:
        st = await backend.stat(norm)
    except Exception as exc:
        raise FileNotFoundError(exc) from exc
    if st.is_dir:
        norm = posixpath.join(norm, "index.html")
        try:
            st = await backend.stat(norm)
        except Exception as exc:
            raise FileNotFoundError(exc) from exc
    if not st.exists or not st.is_file:
        raise FileNotFoundError(norm)
    media_type = _STATIC_MIME.get(posixpath.splitext(norm)[1].lower(), "application/octet-stream")
    data = await backend.read_bytes(norm)
    if media_type in ("text/html", "text/css"):
        dir_rel = posixpath.dirname(norm)
        prefix = prefix_base + ("" if dir_rel in ("", ".") else dir_rel + "/")
        text = data.decode("utf-8", errors="replace")
        return rewrite_root_urls(text, prefix), f"{media_type}; charset=utf-8"
    return data, media_type

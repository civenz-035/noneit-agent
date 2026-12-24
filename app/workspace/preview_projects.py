"""Preview project candidates inside a workspace.

The Preview tab targets the workspace root by default, or an app subfolder
such as ``frontend/`` when the workspace is a monorepo. Filesystem probing is
kept here so HTTP routes and selection persistence stay small.
"""
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.workspace.preview_detect import (
    HEAVY_DIRS,
    detect_unstarted,
    find_static_index,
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
    return (
        not path.is_dir()
        or path.name in _PROJECT_SCAN_SKIP
        or path.name.startswith(".")
    )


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

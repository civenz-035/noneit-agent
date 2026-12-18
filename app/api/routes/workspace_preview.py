"""Smart UI preview auto-discovery for the workspace Preview tab.

Three tiers, checked in order when the UI opens or switches workspace:

1. A local server already running with its working directory inside the
   workspace (started via this endpoint previously, or detected through the
   OS listening-port table).
2. A static site (``index.html``) inside the workspace, served through the
   authenticated ``/agent/workspace/preview-static`` route.
3. An unstarted app project (package.json dev/start script, or a
   FastAPI/Flask app) — reported with its framework and suggested command,
   started only after an explicit opt-in persisted per workspace.
"""
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.routes.workspace import _root_and_candidate
from app.config import get_settings
from app.security import Role, require_auth

router = APIRouter()

HEAVY_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
DISCOVER_SCAN_DEPTH = 3
STATIC_CANDIDATE_DIRS = (".", "web", "public", "dist", "build", "site", "docs")
START_WAIT_SEC = 20.0
AUTOSTART_STORE = Path("data/preview_autostart.json")
REGISTRY_STORE = Path("data/preview_registry.json")
BLOCKED_PORTS = {4098}  # internal model proxy with unauthenticated /shutdown

# Commands we started ourselves: workspace root -> {"port", "command", "pid"}
_started: Dict[str, Dict[str, Any]] = {}
# Agent-pushed preview targets: workspace root -> {"name", "url", "path"?, "source", "updated_at"}
_preview_override: Dict[str, Dict[str, Any]] = {}


def set_preview_override(
    root_str: str,
    name: str,
    url: str,
    path: Optional[str] = None,
    source: str = "agent",
) -> Dict[str, Any]:
    """Store an explicit preview target pushed by the agent or user."""
    entry: Dict[str, Any] = {
        "name": name,
        "url": url,
        "source": source,
        "updated_at": time.time(),
    }
    if path is not None:
        entry["path"] = path
    _preview_override[root_str] = entry
    return entry


def clear_preview_override(root_str: Optional[str] = None) -> None:
    """Clear the explicit preview target for one or all workspace roots."""
    if root_str is None:
        _preview_override.clear()
    else:
        _preview_override.pop(root_str, None)


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _root_str() -> str:
    return str(get_settings().workspace_root.resolve())


def _autostart_enabled(root: str) -> bool:
    return bool(_load_json(AUTOSTART_STORE).get(root))


def _is_port_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _pid_for_port(port: int) -> Optional[int]:
    """Owning pid of a listening localhost port via ss (POSIX) or netstat."""
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=8,
            ).stdout
            match = re.search(r":%d\s+\S+\s+LISTENING\s+(\d+)" % port, out)
        else:
            out = subprocess.run(
                ["ss", "-ltnp"], capture_output=True, text=True, timeout=5
            ).stdout
            match = re.search(r":%d\s.*pid=(\d+)" % port, out)
        return int(match.group(1)) if match else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _listening_ports() -> List[int]:
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=8,
            ).stdout
            pattern = re.compile(r"^\s*TCP\s+\S+:(\d+)\s+\S+\s+LISTENING", re.M)
        else:
            out = subprocess.run(
                ["ss", "-ltn"], capture_output=True, text=True, timeout=5
            ).stdout
            pattern = re.compile(r":(\d+)\s")
        return sorted({int(m.group(1)) for m in pattern.finditer(out) if 0 < int(m.group(1)) < 65536})
    except (OSError, subprocess.SubprocessError):
        return []


def _cwd_of(pid: int) -> Optional[str]:
    try:
        return str(Path("/proc/%d/cwd" % pid).resolve())
    except OSError:
        return None


def _registry_entry(root: str) -> Optional[Dict[str, Any]]:
    entry = _started.get(root) or _load_json(REGISTRY_STORE).get(root)
    port = int(entry.get("port", 0)) if entry else 0
    if not entry or port in BLOCKED_PORTS or not _is_port_listening(port):
        return None
    return entry


def _detect_running_server(root_str: str, root: Path) -> Optional[Dict[str, Any]]:
    """Tier 1: a listening port owned by something in this workspace."""
    entry = _registry_entry(root_str)
    if entry:
        port = int(entry["port"])
        return {"name": root.name, "url": f"http://127.0.0.1:{port}", "port": port, "source": "started"}

    if os.name == "nt":
        return None  # no cwd lookup for arbitrary pids without psutil on Windows

    own_port = int(getattr(get_settings(), "app_port", 0) or 0)
    lowered = root_str.lower()
    for port in _listening_ports():
        if port == own_port or port in BLOCKED_PORTS:
            continue
        pid = _pid_for_port(port)
        cwd = _cwd_of(pid) if pid else None
        if not cwd:
            continue
        if cwd.lower() == lowered or cwd.lower().startswith(lowered + os.sep):
            return {"name": root.name, "url": f"http://127.0.0.1:{port}", "port": port, "source": "process"}
    return None


def _detect_unstarted(root: Path) -> Optional[Dict[str, Any]]:
    """Tier 3: recognise an app project that is not running yet."""
    pkg = root / "package.json"
    if pkg.is_file():
        try:
            manifest = json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        scripts = manifest.get("scripts") or {}
        deps = {**(manifest.get("dependencies") or {}), **(manifest.get("devDependencies") or {})}
        script = "dev" if scripts.get("dev") else ("start" if scripts.get("start") else None)
        if script:
            framework = "node"
            for name in ("vite", "next", "astro", "react-scripts", "svelte"):
                if name in deps:
                    framework = name
                    break
            return {
                "framework": framework,
                "kind": "node",
                "entry": "package.json",
                "command": f"npm run {script}",
            }

    for py_name in ("main.py", "app.py", "server.py"):
        py = root / py_name
        if not py.is_file():
            continue
        try:
            source = py.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        module = py.stem
        if "FastAPI" in source:
            return {
                "framework": "fastapi",
                "kind": "python",
                "entry": py.name,
                "command": f"python -m uvicorn {module}:app --host 127.0.0.1 --port {{port}}",
            }
        if "Flask" in source:
            return {
                "framework": "flask",
                "kind": "python",
                "entry": py.name,
                "command": f"python -m flask --app {module}:app run --port {{port}}",
            }
    return None


def _has_unbuilt_source(directory: Path) -> bool:
    """True when the folder looks like raw .tsx/.vue/.jsx source needing a bundler."""
    for marker_dir in (directory, directory / "src"):
        if not marker_dir.is_dir():
            continue
        try:
            for child in marker_dir.iterdir():
                if child.suffix in (".tsx", ".vue", ".jsx"):
                    return True
        except OSError:
            continue
    return False


def _find_static_index(root: Path) -> Optional[Path]:
    """Tier 2: shallow scan for a servable static index.html."""
    for rel in STATIC_CANDIDATE_DIRS:
        base = root / rel
        if not base.is_dir():
            continue
        direct = base / "index.html"
        if direct.is_file() and not _has_unbuilt_source(base):
            return direct
        if rel == ".":
            continue
        if len(base.relative_to(root).parts) >= DISCOVER_SCAN_DEPTH:
            continue
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for sub in entries:
            if sub.name in HEAVY_DIRS or not sub.is_dir():
                continue
            candidate = sub / "index.html"
            if candidate.is_file() and not _has_unbuilt_source(sub):
                return candidate
    return None


@router.get(
    "/agent/workspace/preview/discover",
    dependencies=[Depends(require_auth(Role.READER))],
)
def discover_preview() -> Dict[str, Any]:
    """Three-tier discovery for the Preview tab (cheap, no side effects)."""
    root_str = _root_str()
    root = Path(root_str)
    base = {"workspace_root": root_str, "autostart": _autostart_enabled(root_str)}

    override = _preview_override.get(root_str)
    if override:
        status = "static" if override.get("path") else "running"
        return {
            **base,
            "tier": 0,
            "status": status,
            "app": override,
            "updated_at": override.get("updated_at"),
        }

    running = _detect_running_server(root_str, root)
    if running:
        return {**base, "tier": 1, "status": "running", "app": running}

    static = _find_static_index(root)
    if static:
        rel = static.relative_to(root).as_posix()
        return {
            **base,
            "tier": 2,
            "status": "static",
            "app": {"name": root.name, "path": rel, "url": f"/api/agent/workspace/preview-static/{rel}"},
        }

    unstarted = _detect_unstarted(root)
    if unstarted:
        return {**base, "tier": 3, "status": "unstarted", "app": unstarted}

    return {**base, "tier": 0, "status": "empty", "app": None}


@router.get(
    "/agent/workspace/preview-static/{file_path:path}",
    dependencies=[Depends(require_auth(Role.READER))],
)
def serve_preview_static(file_path: str) -> FileResponse:
    """Serve workspace files for the static-site preview iframe (traversal-safe)."""
    _root, candidate = _root_and_candidate(file_path)
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % file_path)
    return FileResponse(candidate)


class AutostartRequest(BaseModel):
    enabled: bool


@router.post(
    "/agent/workspace/preview/autostart",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
def set_autostart(request: AutostartRequest) -> Dict[str, Any]:
    """Persist the opt-in auto-start flag for the current workspace root."""
    root_str = _root_str()
    store = _load_json(AUTOSTART_STORE)
    if request.enabled:
        store[root_str] = True
    else:
        store.pop(root_str, None)
    _save_json(AUTOSTART_STORE, store)
    return {"workspace_root": root_str, "autostart": request.enabled}


@router.post(
    "/agent/workspace/preview/start",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
def start_preview() -> Dict[str, Any]:
    """Start the detected unstarted app (Tier 3) and wait for its port."""
    root_str = _root_str()
    root = Path(root_str)
    detected = _detect_unstarted(root)
    if not detected:
        raise HTTPException(status_code=400, detail="no startable app found in workspace")

    port = _free_port()
    command = detected["command"].replace("{port}", str(port))
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(root),
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail="failed to start: %s" % exc)

    deadline = time.time() + START_WAIT_SEC
    while time.time() < deadline:
        if _is_port_listening(port):
            break
        if proc.poll() is not None:
            raise HTTPException(status_code=500, detail="app exited during startup")
        time.sleep(0.5)
    else:
        proc.terminate()
        raise HTTPException(status_code=504, detail="app did not open a port in time")

    entry = {"port": port, "command": command, "pid": proc.pid}
    _started[root_str] = entry
    store = _load_json(REGISTRY_STORE)
    store[root_str] = entry
    _save_json(REGISTRY_STORE, store)
    return {
        "workspace_root": root_str,
        "status": "running",
        "app": {"name": root.name, "url": f"http://127.0.0.1:{port}", "port": port},
        "command": command,
    }

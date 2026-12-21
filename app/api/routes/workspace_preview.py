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
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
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
_APP_REPO_ROOT = Path(__file__).resolve().parents[3]
_PY_SCAN_DIRS = (".", "app", "src", "backend")
_PY_ENTRY_NAMES = ("main.py", "app.py", "server.py")
_FASTAPI_RE = re.compile(r"^([A-Za-z_]\w*)\s*=\s*FastAPI\s*\(", re.M)
_FLASK_RE = re.compile(r"^([A-Za-z_]\w*)\s*=\s*Flask\s*\(", re.M)
# CLI flags that force common Node dev servers onto our chosen loopback port
# (overrides hardcoded ports such as vite.config server.port).
_NODE_PORT_FLAGS = {
    "vite": ("--port", "{port}", "--host", "{host}"),
    "svelte": ("--port", "{port}", "--host", "{host}"),
    "astro": ("--port", "{port}", "--host", "{host}"),
    "next": ("-p", "{port}", "-H", "{host}"),
}
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::"}
_STATIC_PREFIX = "/api/agent/workspace/preview-static/"
_ROOT_ATTR_RE = re.compile(
    r"""(\b(?:src|href|action)\s*=\s*)(["'])/(?!/)""", re.IGNORECASE
)
_ROOT_CSS_URL_RE = re.compile(r"""(url\(\s*["']?)/(?!/)""", re.IGNORECASE)
_STATIC_MIME = {
    ".html": "text/html",
    ".htm": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".map": "application/json",
}
_LOOPBACK_HEX_V4 = {"00000000", "0100007F"}
_LOOPBACK_HEX_V6 = {
    "00000000000000000000000000000000",
    "00000000000000000000000001000000",
}
_STDERR_TAIL_CHARS = 500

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


def _preview_host() -> str:
    """Host that serves workspace preview dev servers for this app instance.

    When the app is configured on a non-loopback bind address (e.g. a
    Tailscale IP on a remote host), preview servers bind the same address so
    a browser on another machine loads pages, assets and HMR directly instead
    of resolving ``127.0.0.1`` to its own device. Loopback-only setups keep
    127.0.0.1.
    """
    host = str(getattr(get_settings(), "app_host", "") or "").strip().strip("[]")
    if not host or host.lower() in _LOOPBACK_HOSTS or any(ch in host for ch in " /?#"):
        return "127.0.0.1"
    return host


def _preview_url(port: int, host: Optional[str] = None) -> str:
    target = host or _preview_host()
    literal = f"[{target}]" if ":" in target and not target.startswith("[") else target
    return f"http://{literal}:{port}"


def _autostart_enabled(root: str) -> bool:
    return bool(_load_json(AUTOSTART_STORE).get(root))


def _is_port_listening(port: int) -> bool:
    for host in dict.fromkeys((_preview_host(), "127.0.0.1")):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.25)
                if sock.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def _free_port() -> int:
    host = _preview_host()
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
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


def _resolve_python_binary(root: Path) -> str:
    """Resolve Python interpreter: workspace .venv/venv, then sys.executable/PATH."""
    candidates = [
        root / ".venv" / "bin" / "python",
        root / ".venv" / "Scripts" / "python.exe",
        root / "venv" / "bin" / "python",
        root / "venv" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    if sys.executable:
        return sys.executable
    return shutil.which("python3") or shutil.which("python") or "python"


def _quote_arg(value: str) -> str:
    if os.name == "nt":
        return f'"{value}"' if any(ch in value for ch in (" ", "\t")) else value
    return shlex.quote(value)


def _self_server_entry(root: Path) -> Optional[Dict[str, Any]]:
    """Fast path when the active workspace is this running noneit-agent repo or its app/ dir."""
    try:
        resolved = root.resolve()
        repo = _APP_REPO_ROOT.resolve()
        same = resolved == repo or resolved == (repo / "app").resolve()
    except OSError:
        same = False
    if not same:
        return None
    own_port = int(getattr(get_settings(), "app_port", 0) or 0)
    if not own_port or own_port in BLOCKED_PORTS:
        return None
    return {
        "name": repo.name,
        "url": "/ui/",
        "port": own_port,
        "source": "self",
    }


def _parse_proc_net_tcp(text: str, v6: bool = False) -> List[int]:
    """Extract listening ports bound to 0.0.0.0 / 127.0.0.1 / :: / ::1."""
    allowed_addrs = _LOOPBACK_HEX_V6 if v6 else _LOOPBACK_HEX_V4
    ports: List[int] = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4 or parts[3].upper() != "0A":  # TCP_LISTEN
            continue
        local = parts[1]
        if ":" not in local:
            continue
        addr_hex, port_hex = local.rsplit(":", 1)
        if addr_hex.upper() not in allowed_addrs:
            continue
        try:
            port = int(port_hex, 16)
        except ValueError:
            continue
        if 0 < port < 65536 and port not in BLOCKED_PORTS:
            ports.append(port)
    return ports


def _listening_ports() -> List[int]:
    ports: set = set()
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=8,
            ).stdout
            pattern = re.compile(r"^\s*TCP\s+\S+:(\d+)\s+\S+\s+LISTENING", re.M)
            for m in pattern.finditer(out):
                port = int(m.group(1))
                if 0 < port < 65536 and port not in BLOCKED_PORTS:
                    ports.add(port)
        except (OSError, subprocess.SubprocessError):
            pass
        return sorted(ports)

    for path_str, is_v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        proc_path = Path(path_str)
        if proc_path.is_file():
            try:
                ports.update(_parse_proc_net_tcp(proc_path.read_text(encoding="utf-8", errors="ignore"), v6=is_v6))
            except OSError:
                pass
    try:
        out = subprocess.run(
            ["ss", "-ltn"], capture_output=True, text=True, timeout=5
        ).stdout
        pattern = re.compile(r":(\d+)\s")
        for m in pattern.finditer(out):
            port = int(m.group(1))
            if 0 < port < 65536 and port not in BLOCKED_PORTS:
                ports.add(port)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(ports)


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
        host = str(entry.get("host") or "127.0.0.1")
        return {"name": root.name, "url": _preview_url(port, host), "port": port, "source": "started"}

    self_entry = _self_server_entry(root)
    if self_entry:
        return self_entry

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


def _dotted_module(root: Path, py_file: Path) -> str:
    rel = py_file.relative_to(root).with_suffix("")
    return ".".join(rel.parts)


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
            command = f"npm run {script}"
            flags = _NODE_PORT_FLAGS.get(framework)
            if flags:
                host = _preview_host()
                resolved = [flag.replace("{host}", host) for flag in flags]
                command = f"{command} -- {' '.join(resolved)}"
            return {
                "framework": framework,
                "kind": "node",
                "entry": "package.json",
                "command": command,
                # PORT covers react-scripts/express-style servers; BROWSER keeps
                # react-scripts from opening the user's default browser.
                "env": {"PORT": "{port}", "BROWSER": "none"},
            }

    python_bin = _quote_arg(_resolve_python_binary(root))
    for rel_dir in _PY_SCAN_DIRS:
        base = root if rel_dir == "." else root / rel_dir
        if not base.is_dir():
            continue
        for py_name in _PY_ENTRY_NAMES:
            py = base / py_name
            if not py.is_file():
                continue
            try:
                source = py.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            module = _dotted_module(root, py)
            entry_rel = py.relative_to(root).as_posix()
            run_cwd = root
            if (
                rel_dir == "."
                and root.name
                and root.parent != root
                and re.search(rf"\b(?:from|import)\s+{re.escape(root.name)}(?:\.|\b)", source)
            ):
                # Workspace points directly at a package dir (e.g. .../app) whose code
                # imports itself by package name (from app.api.routes ...).
                run_cwd = root.parent
                module = f"{root.name}.{py.stem}"
            match = _FASTAPI_RE.search(source)
            if match or "FastAPI" in source:
                app_var = match.group(1) if match else "app"
                return {
                    "framework": "fastapi",
                    "kind": "python",
                    "entry": entry_rel,
                    "module": f"{module}:{app_var}",
                    "cwd": str(run_cwd),
                    "command": f"{python_bin} -m uvicorn {module}:{app_var} --host {_preview_host()} --port {{port}}",
                }
            match = _FLASK_RE.search(source)
            if match or "Flask" in source:
                app_var = match.group(1) if match else "app"
                return {
                    "framework": "flask",
                    "kind": "python",
                    "entry": entry_rel,
                    "module": f"{module}:{app_var}",
                    "cwd": str(run_cwd),
                    "command": f"{python_bin} -m flask --app {module}:{app_var} run --port {{port}}",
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


def _static_app_root(root: Path, candidate: Path) -> Path:
    """Nearest ancestor with an index.html (the built app's document root)."""
    current = candidate.parent
    for parent in (current, *current.parents):
        if (parent / "index.html").is_file():
            return parent
        if parent == root or parent.parent == parent:
            break
    return current


def _rewrite_root_urls(text: str, prefix: str) -> str:
    """Point root-relative asset URLs (``/assets/...``) at the preview prefix."""
    text = _ROOT_ATTR_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{prefix}", text)
    return _ROOT_CSS_URL_RE.sub(lambda m: f"{m.group(1)}{prefix}", text)


@router.get(
    "/agent/workspace/preview-static/{file_path:path}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def serve_preview_static(file_path: str):
    """Serve workspace files for the static-site preview iframe (traversal-safe)."""
    root, candidate = _root_and_candidate(file_path)
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % file_path)
    media_type = _STATIC_MIME.get(candidate.suffix.lower(), "application/octet-stream")
    if media_type in ("text/html", "text/css"):
        app_root = _static_app_root(root, candidate)
        rel = app_root.relative_to(root).as_posix()
        prefix = _STATIC_PREFIX + ("" if rel == "." else rel + "/")
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        rewritten = _rewrite_root_urls(text, prefix)
        return Response(
            content=rewritten,
            media_type=f"{media_type}; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )
    return FileResponse(candidate, media_type=media_type)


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


def _read_log_tail(log_file: Optional[Any], limit: int = _STDERR_TAIL_CHARS) -> str:
    if log_file is None:
        return ""
    try:
        log_file.flush()
        log_file.seek(0)
        data = log_file.read()
        text = data.decode("utf-8", errors="replace") if isinstance(data, (bytes, bytearray)) else str(data)
        text = text.strip()
        if len(text) > limit:
            return text[-limit:]
        return text
    except OSError:
        return ""


def _terminate_process(proc: subprocess.Popen) -> None:
    """Stop a started dev server including child processes (Windows shell tree)."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10,
            )
        else:
            proc.terminate()
    except (OSError, subprocess.SubprocessError):
        try:
            proc.terminate()
        except OSError:
            pass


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
    run_cwd = detected.get("cwd") or str(root)
    env = os.environ.copy()
    for key, value in (detected.get("env") or {}).items():
        env[str(key)] = str(value).replace("{port}", str(port))
    log_file = tempfile.TemporaryFile(mode="w+b")
    try:
        proc = subprocess.Popen(
            command,
            cwd=run_cwd,
            shell=True,
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        log_file.close()
        raise HTTPException(status_code=500, detail="failed to start: %s" % exc)

    deadline = time.time() + START_WAIT_SEC
    try:
        while time.time() < deadline:
            if _is_port_listening(port):
                break
            if proc.poll() is not None:
                tail = _read_log_tail(log_file)
                detail = "app exited during startup"
                if tail:
                    detail = f"{detail}: {tail}"
                raise HTTPException(status_code=500, detail=detail)
            time.sleep(0.5)
        else:
            _terminate_process(proc)
            tail = _read_log_tail(log_file)
            detail = "app did not open a port in time"
            if tail:
                detail = f"{detail}: {tail}"
            raise HTTPException(status_code=504, detail=detail)
    finally:
        try:
            log_file.close()
        except OSError:
            pass

    entry = {"port": port, "command": command, "pid": proc.pid, "host": _preview_host()}
    _started[root_str] = entry
    store = _load_json(REGISTRY_STORE)
    store[root_str] = entry
    _save_json(REGISTRY_STORE, store)
    return {
        "workspace_root": root_str,
        "status": "running",
        "app": {"name": root.name, "url": _preview_url(port, entry["host"]), "port": port},
        "command": command,
    }

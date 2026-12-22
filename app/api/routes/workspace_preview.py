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

Detection helpers live in ``app.workspace.preview_detect``.
"""
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.api.routes.workspace import _root_and_candidate
from app.config import get_settings
from app.security import Role, require_auth
from app.workspace.preview_detect import (
    BLOCKED_PORTS,
    HEAVY_DIRS,  # noqa: F401 - re-exported for workspace_preview_fix
    _STATIC_MIME,
    _STATIC_PREFIX,
    detect_running_server,
    detect_unstarted,
    find_static_index,
    parse_proc_net_tcp,
    registry_entry,
    resolve_python_binary,
    rewrite_root_urls,
    self_server_entry,
    static_app_root,
)

router = APIRouter()

START_WAIT_SEC = 20.0
AUTOSTART_STORE = Path("data/preview_autostart.json")
REGISTRY_STORE = Path("data/preview_registry.json")
_APP_REPO_ROOT = Path(__file__).resolve().parents[3]
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::"}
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


def _parse_proc_net_tcp(text: str, v6: bool = False):
    return parse_proc_net_tcp(text, v6=v6, blocked_ports=BLOCKED_PORTS)


def _resolve_python_binary(root: Path) -> str:
    return resolve_python_binary(root)


def _self_server_entry(root: Path) -> Optional[Dict[str, Any]]:
    return self_server_entry(
        root,
        app_repo_root=_APP_REPO_ROOT,
        get_settings=get_settings,
        blocked_ports=BLOCKED_PORTS,
    )


def _registry_entry(root: str) -> Optional[Dict[str, Any]]:
    return registry_entry(
        root,
        started=_started,
        registry_store=REGISTRY_STORE,
        is_port_listening=_is_port_listening,
        load_json=_load_json,
        blocked_ports=BLOCKED_PORTS,
    )


def _detect_running_server(root_str: str, root: Path) -> Optional[Dict[str, Any]]:
    return detect_running_server(
        root_str,
        root,
        registry_entry_fn=_registry_entry,
        self_entry_fn=_self_server_entry,
        get_settings=get_settings,
        preview_url=_preview_url,
        blocked_ports=BLOCKED_PORTS,
    )


def _detect_unstarted(root: Path) -> Optional[Dict[str, Any]]:
    return detect_unstarted(root, _preview_host())


def _find_static_index(root: Path) -> Optional[Path]:
    return find_static_index(root)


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
async def serve_preview_static(file_path: str):
    """Serve workspace files for the static-site preview iframe (traversal-safe)."""
    root, candidate = _root_and_candidate(file_path)
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % file_path)
    media_type = _STATIC_MIME.get(candidate.suffix.lower(), "application/octet-stream")
    if media_type in ("text/html", "text/css"):
        app_root = static_app_root(root, candidate)
        rel = app_root.relative_to(root).as_posix()
        prefix = _STATIC_PREFIX + ("" if rel == "." else rel + "/")
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        rewritten = rewrite_root_urls(text, prefix)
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

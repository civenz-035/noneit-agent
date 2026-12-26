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
import base64
import hashlib
import hmac
import json
import os
import posixpath
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.api.routes import workspace_preview_projects as preview_projects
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


def _preview_context(session_id: Optional[str], target: Optional[str]) -> tuple:
    """Resolve (workspace root, project, explicit, app root, token mode)."""
    root = preview_projects.resolve_workspace_root(session_id, target)
    project, explicit = preview_projects.resolve_selected_project(root)
    app_root = preview_projects.project_directory(root, project)
    return root, project, explicit, app_root, bool(session_id or target)


def _token_key() -> bytes:
    return _PREVIEW_TOKEN_KEY


_PREVIEW_TOKEN_KEY = secrets.token_bytes(32)


def _key_token(key: str) -> str:
    raw = key.encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_token_key(), raw, hashlib.sha256).digest()[:16]
    return f"{encoded}.{base64.urlsafe_b64encode(sig).decode('ascii').rstrip('=')}"


def _root_token(root: Path) -> str:
    return _key_token(str(root.resolve()))


def _key_from_token(token: str) -> str:
    encoded, _, signature = token.partition(".")
    if not encoded or not signature:
        raise HTTPException(status_code=400, detail="invalid preview root token")
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        expected = hmac.new(_token_key(), raw, hashlib.sha256).digest()[:16]
        provided = base64.urlsafe_b64decode(
            (signature + "=" * (-len(signature) % 4)).encode("ascii")
        )
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="invalid preview root token")
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(status_code=400, detail="invalid preview root token")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="invalid preview root token")


def _root_from_token(token: str) -> Path:
    return Path(_key_from_token(token)).resolve()


def _static_url(root: Any, rel_path: str, *, token_mode: bool) -> str:
    rel = rel_path.replace("\\", "/").lstrip("/")
    quoted = quote(rel, safe="/")
    if token_mode:
        key = root if isinstance(root, str) else str(root.resolve())
        return f"{_STATIC_PREFIX}r/{_key_token(key)}/{quoted}"
    return f"{_STATIC_PREFIX}{quoted}"


@router.get(
    "/agent/workspace/preview/discover",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def discover_preview(
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Three-tier discovery for the Preview tab (cheap, no side effects)."""
    backend = await preview_projects.resolve_preview_backend(session_id, target)
    if backend.kind != "local":
        payload = await preview_projects.project_payload_backend(backend)
        return await preview_projects.discover_over_backend(
            backend,
            payload,
            override=_preview_override,
            url_for=lambda key, rel: _static_url(key, rel, token_mode=True),
        )
    root = Path(backend.root_path).resolve()
    project, explicit = await preview_projects.resolve_selected_project_backend(backend)
    app_root = preview_projects.project_directory(root, project)
    token_mode = bool(session_id or target)
    root_str = str(root)
    app_root_str = str(app_root)
    base = {
        "workspace_root": root_str,
        "app_root": app_root_str,
        "project": project,
        "project_explicit": explicit,
        "autostart": _autostart_enabled(app_root_str),
        "projects": preview_projects.list_preview_projects(root),
    }

    override = _preview_override.get(app_root_str) or _preview_override.get(root_str)
    if override:
        entry = dict(override)
        if entry.get("path") and token_mode:
            entry["url"] = _static_url(root, entry["path"], token_mode=True)
        status = "static" if entry.get("path") else "running"
        return {
            **base,
            "tier": 0,
            "status": status,
            "app": entry,
            "updated_at": entry.get("updated_at"),
        }

    running = _detect_running_server(app_root_str, app_root)
    if running:
        return {**base, "tier": 1, "status": "running", "app": running}

    static = _find_static_index(app_root)
    if static:
        static_rel = static.relative_to(app_root).as_posix()
        full_rel = static_rel if project == "." else f"{project}/{static_rel}"
        return {
            **base,
            "tier": 2,
            "status": "static",
            "app": {
                "name": app_root.name,
                "path": full_rel,
                "url": _static_url(root, full_rel, token_mode=token_mode),
            },
        }

    unstarted = _detect_unstarted(app_root)
    if unstarted:
        return {
            **base,
            "tier": 3,
            "status": "unstarted",
            "app": {**unstarted, "name": app_root.name, "project": project},
        }

    return {**base, "tier": 0, "status": "empty", "app": None}


def _static_candidate(root: Path, file_path: str) -> Path:
    candidate = (root / file_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="path must stay inside the workspace"
        )
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="not a file: %s" % file_path)
    return candidate


async def _serve_static_file(root: Path, file_path: str, prefix_base: str):
    root = root.resolve()
    candidate = _static_candidate(root, file_path)
    media_type = _STATIC_MIME.get(candidate.suffix.lower(), "application/octet-stream")
    if media_type in ("text/html", "text/css"):
        app_root = static_app_root(root, candidate)
        rel = app_root.relative_to(root).as_posix()
        prefix = prefix_base + ("" if rel == "." else rel + "/")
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


@router.get(
    "/agent/workspace/preview-static/r/{root_token}/{file_path:path}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def serve_preview_static_token(root_token: str, file_path: str):
    """Serve static preview files for a session workspace (self-contained URLs)."""
    key = _key_from_token(root_token)
    prefix_base = f"{_STATIC_PREFIX}r/{root_token}/"
    if key.startswith("ssh://"):
        backend = await preview_projects.backend_from_key(key)
        try:
            if not await backend.is_dir("."):
                raise HTTPException(status_code=404, detail="preview root not found")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Unable to reach workspace: {exc}")
        try:
            content, media_type = await preview_projects.load_static_file_backend(
                backend, file_path, prefix_base
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="not a file: %s" % file_path)
        headers = {"Cache-Control": "no-store"} if isinstance(content, str) else None
        return Response(content=content, media_type=media_type, headers=headers)
    root = Path(key).resolve()
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="preview root not found")
    return await _serve_static_file(root, file_path, prefix_base)


@router.get(
    "/agent/workspace/preview-static/{file_path:path}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def serve_preview_static(file_path: str):
    """Serve workspace files for the static-site preview iframe (traversal-safe)."""
    root = get_settings().workspace_root.resolve()
    return await _serve_static_file(root, file_path, _STATIC_PREFIX)


class AutostartRequest(BaseModel):
    enabled: bool


@router.post(
    "/agent/workspace/preview/autostart",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
def set_autostart(
    request: AutostartRequest,
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Persist the opt-in auto-start flag for the selected preview project."""
    root, project, _explicit, app_root, _token = _preview_context(session_id, target)
    app_key = str(app_root)
    store = _load_json(AUTOSTART_STORE)
    if request.enabled:
        store[app_key] = True
    else:
        store.pop(app_key, None)
    _save_json(AUTOSTART_STORE, store)
    return {
        "workspace_root": str(root),
        "app_root": app_key,
        "project": project,
        "autostart": request.enabled,
    }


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
def start_preview(
    session_id: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Start the detected unstarted app (Tier 3) and wait for its port."""
    root, project, _explicit, app_root, _token = _preview_context(session_id, target)
    app_root_str = str(app_root)
    detected = _detect_unstarted(app_root)
    if not detected:
        raise HTTPException(status_code=400, detail="no startable app found in workspace")

    port = _free_port()
    command = detected["command"].replace("{port}", str(port))
    run_cwd = detected.get("cwd") or app_root_str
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
    _started[app_root_str] = entry
    store = _load_json(REGISTRY_STORE)
    store[app_root_str] = entry
    _save_json(REGISTRY_STORE, store)
    return {
        "workspace_root": str(root),
        "app_root": app_root_str,
        "project": project,
        "status": "running",
        "app": {"name": app_root.name, "url": _preview_url(port, entry["host"]), "port": port},
        "command": command,
    }

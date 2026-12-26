"""Detection helpers for the workspace Preview tab.

Finds running dev servers, static site entry points, and unstarted app
projects (Node, FastAPI, Flask) inside a workspace. Pure filesystem and
process probes; the HTTP routes and mutable state live in
``app.api.routes.workspace_preview``.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

HEAVY_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
DISCOVER_SCAN_DEPTH = 3
STATIC_CANDIDATE_DIRS = (".", "web", "public", "dist", "build", "site", "docs")
BLOCKED_PORTS = {4098}  # internal model proxy with unauthenticated /shutdown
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


def parse_proc_net_tcp(
    text: str, v6: bool = False, blocked_ports: Optional[set] = None
) -> List[int]:
    """Extract listening ports bound to 0.0.0.0 / 127.0.0.1 / :: / ::1."""
    blocked = BLOCKED_PORTS if blocked_ports is None else blocked_ports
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
        if 0 < port < 65536 and port not in blocked:
            ports.append(port)
    return ports


def listening_ports(blocked_ports: Optional[set] = None) -> List[int]:
    blocked = BLOCKED_PORTS if blocked_ports is None else blocked_ports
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
                if 0 < port < 65536 and port not in blocked:
                    ports.add(port)
        except (OSError, subprocess.SubprocessError):
            pass
        return sorted(ports)

    for path_str, is_v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        proc_path = Path(path_str)
        if proc_path.is_file():
            try:
                ports.update(
                    parse_proc_net_tcp(
                        proc_path.read_text(encoding="utf-8", errors="ignore"),
                        v6=is_v6,
                        blocked_ports=blocked,
                    )
                )
            except OSError:
                pass
    try:
        out = subprocess.run(
            ["ss", "-ltn"], capture_output=True, text=True, timeout=5
        ).stdout
        pattern = re.compile(r":(\d+)\s")
        for m in pattern.finditer(out):
            port = int(m.group(1))
            if 0 < port < 65536 and port not in blocked:
                ports.add(port)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(ports)


def cwd_of(pid: int) -> Optional[str]:
    try:
        return str(Path("/proc/%d/cwd" % pid).resolve())
    except OSError:
        return None


def pid_for_port(port: int) -> Optional[int]:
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


def resolve_python_binary(root: Path) -> str:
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


def quote_arg(value: str) -> str:
    if os.name == "nt":
        return f'"{value}"' if any(ch in value for ch in (" ", "\t")) else value
    return shlex.quote(value)


def self_server_entry(
    root: Path,
    *,
    app_repo_root: Path,
    get_settings: Callable[[], Any],
    blocked_ports: Optional[set] = None,
) -> Optional[Dict[str, Any]]:
    """Fast path when the active workspace is this running noneit-agent repo or its app/ dir."""
    blocked = BLOCKED_PORTS if blocked_ports is None else blocked_ports
    try:
        resolved = root.resolve()
        repo = app_repo_root.resolve()
        same = resolved == repo or resolved == (repo / "app").resolve()
    except OSError:
        same = False
    if not same:
        return None
    own_port = int(getattr(get_settings(), "app_port", 0) or 0)
    if not own_port or own_port in blocked:
        return None
    return {
        "name": repo.name,
        "url": "/ui/",
        "port": own_port,
        "source": "self",
    }


def registry_entry(
    root: str,
    *,
    started: Dict[str, Dict[str, Any]],
    registry_store: Path,
    is_port_listening: Callable[[int], bool],
    load_json: Callable[[Path], Dict[str, Any]],
    blocked_ports: Optional[set] = None,
) -> Optional[Dict[str, Any]]:
    blocked = BLOCKED_PORTS if blocked_ports is None else blocked_ports
    entry = started.get(root) or load_json(registry_store).get(root)
    port = int(entry.get("port", 0)) if entry else 0
    if not entry or port in blocked or not is_port_listening(port):
        return None
    return entry


def detect_running_server(
    root_str: str,
    root: Path,
    *,
    registry_entry_fn: Callable[[str], Optional[Dict[str, Any]]],
    self_entry_fn: Callable[[Path], Optional[Dict[str, Any]]],
    get_settings: Callable[[], Any],
    preview_url: Callable[[int, Optional[str]], str],
    blocked_ports: Optional[set] = None,
    ports_fn: Callable[[], List[int]] = listening_ports,
    pid_fn: Callable[[int], Optional[int]] = pid_for_port,
    cwd_fn: Callable[[int], Optional[str]] = cwd_of,
) -> Optional[Dict[str, Any]]:
    """Tier 1: a listening port owned by something in this workspace."""
    blocked = BLOCKED_PORTS if blocked_ports is None else blocked_ports
    entry = registry_entry_fn(root_str)
    if entry:
        port = int(entry["port"])
        host = str(entry.get("host") or "127.0.0.1")
        return {"name": root.name, "url": preview_url(port, host), "port": port, "source": "started"}

    self_entry = self_entry_fn(root)
    if self_entry:
        return self_entry

    if os.name == "nt":
        return None  # no cwd lookup for arbitrary pids without psutil on Windows

    own_port = int(getattr(get_settings(), "app_port", 0) or 0)
    lowered = root_str.lower()
    for port in ports_fn():
        if port == own_port or port in blocked:
            continue
        pid = pid_fn(port)
        cwd = cwd_fn(pid) if pid else None
        if not cwd:
            continue
        if cwd.lower() == lowered or cwd.lower().startswith(lowered + os.sep):
            return {"name": root.name, "url": f"http://127.0.0.1:{port}", "port": port, "source": "process"}
    return None


def dotted_module(root: Path, py_file: Path) -> str:
    rel = py_file.relative_to(root).with_suffix("")
    return ".".join(rel.parts)


def detect_unstarted(root: Path, preview_host: str) -> Optional[Dict[str, Any]]:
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
                resolved = [flag.replace("{host}", preview_host) for flag in flags]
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

    python_bin = quote_arg(resolve_python_binary(root))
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
            module = dotted_module(root, py)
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
                    "command": f"{python_bin} -m uvicorn {module}:{app_var} --host {preview_host} --port {{port}}",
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


def has_unbuilt_source(directory: Path) -> bool:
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


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def find_static_index(root: Path) -> Optional[Path]:
    """Tier 2: shallow scan for a servable static index.html."""
    for rel in STATIC_CANDIDATE_DIRS:
        base = root / rel
        if not _safe_is_dir(base):
            continue
        direct = base / "index.html"
        if _safe_is_file(direct) and not has_unbuilt_source(base):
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
            if sub.name in HEAVY_DIRS or not _safe_is_dir(sub):
                continue
            candidate = sub / "index.html"
            if _safe_is_file(candidate) and not has_unbuilt_source(sub):
                return candidate
    return None


def static_app_root(root: Path, candidate: Path) -> Path:
    """Nearest ancestor with an index.html (the built app's document root)."""
    current = candidate.parent
    for parent in (current, *current.parents):
        if _safe_is_file(parent / "index.html"):
            return parent
        if parent == root or parent.parent == parent:
            break
    return current


def rewrite_root_urls(text: str, prefix: str) -> str:
    """Point root-relative asset URLs (``/assets/...``) at the preview prefix."""
    base = prefix if prefix.endswith("/") else prefix + "/"
    text = _ROOT_ATTR_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{base}", text)
    return _ROOT_CSS_URL_RE.sub(lambda m: f"{m.group(1)}{base}", text)

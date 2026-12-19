"""One-click auto-fix recipes for Preview errors (non-technical users).

The Preview tab sends the error text it saw; this module matches it against a
small set of safe, workspace-scoped recipes:

- ``select_subdir``: workspace opened one level too high (e.g. a monorepo root
  whose runnable app lives in ``frontend/``) -> move the workspace root there.
- ``npm_install``: Node app missing ``node_modules`` / dependency errors.
- ``npm_build``: Node app that serves ``dist/`` but has never been built.
- ``pip_install``: Python app with a missing module / ``requirements.txt``.

Commands are fixed templates (no user-controlled shell), and every path stays
inside the current workspace. When nothing matches, the response still carries
an ``ai_prompt`` the UI can hand to the chat agent.
"""
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.routes import workspace_preview
from app.config import get_settings
from app.security import Role, require_auth
from app.settings_store import set_override

router = APIRouter()

INSTALL_TIMEOUT_SEC = 240
LOG_TAIL_CHARS = 1200
_JS_MISSING_RE = re.compile(
    r"(not found|cannot find module|err_module_not_found|is not recognized)", re.I
)
_PY_MISSING_RE = re.compile(
    r"(ModuleNotFoundError|No module named|ImportError)", re.I
)
_PY_MODULE_RE = re.compile(r"""No module named ['"]?([A-Za-z0-9_]+)""")
_PIP_NAME_MAP = {
    "dotenv": "python-dotenv",
    "yaml": "pyyaml",
    "PIL": "pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
}
_PREFERRED_SUBDIRS = ("frontend", "web", "client", "ui", "app", "site", "server", "backend")
_HEAVY_DIRS = workspace_preview.HEAVY_DIRS


class AutoFixRequest(BaseModel):
    error: str = ""
    framework: Optional[str] = None
    kind: Optional[str] = None


def _tail(text: str, limit: int = LOG_TAIL_CHARS) -> str:
    text = (text or "").strip()
    return text[-limit:]


def _root_str() -> str:
    return str(get_settings().workspace_root.resolve())


def _run(cmd: Any, cwd: Path, timeout: int = INSTALL_TIMEOUT_SEC) -> Tuple[int, str]:
    """Run a fixed recipe command; returns (returncode, log tail)."""
    use_shell = isinstance(cmd, str)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            shell=use_shell,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        return 127, str(exc)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return 124, _tail(f"timeout after {timeout}s\n{out}")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    output = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
    return proc.returncode, _tail(output)


def _find_app_subdir(root: Path) -> Optional[Path]:
    """Locate a single runnable app folder when the root itself is not one."""
    found: List[Tuple[int, Path]] = []
    for depth in (1, 2):
        bases = [root] if depth == 1 else [
            p for p in root.iterdir()
            if p.is_dir() and p.name not in _HEAVY_DIRS and not p.name.startswith(".")
        ]
        for base in bases:
            if not base.is_dir():
                continue
            try:
                entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for entry in entries:
                if not entry.is_dir():
                    continue
                if entry.name in _HEAVY_DIRS or entry.name.startswith("."):
                    continue
                detected = workspace_preview._detect_unstarted(entry)
                if not detected:
                    continue
                name = entry.name.lower()
                priority = _PREFERRED_SUBDIRS.index(name) if name in _PREFERRED_SUBDIRS else len(_PREFERRED_SUBDIRS)
                found.append((priority * 10 + depth, entry))
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    if found[0][0] >= len(_PREFERRED_SUBDIRS) * 10 and len(found) > 1:
        return None  # ambiguous: several non-standard app folders
    return found[0][1]


def _read_manifest(directory: Path) -> Dict[str, Any]:
    try:
        data = json.loads((directory / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _result(
    root: str,
    recipe: Optional[str],
    title: str,
    steps: List[str],
    fixed: bool,
    next_action: str,
    detail: str = "",
    log: str = "",
) -> Dict[str, Any]:
    return {
        "workspace_root": root,
        "fixed": fixed,
        "recipe": recipe,
        "title": title,
        "steps": steps,
        "detail": detail,
        "log": log,
        "next": next_action,
    }


def _apply_subdir_fix(root: Path) -> Optional[Dict[str, Any]]:
    subdir = _find_app_subdir(root)
    if not subdir:
        return None
    rel = subdir.relative_to(root).as_posix()
    set_override("WORKSPACE_ROOT", str(subdir))
    get_settings.cache_clear()
    workspace_preview.clear_preview_override()
    return _result(
        root=str(subdir.resolve()),
        recipe="select_subdir",
        title=f"ย้าย workspace ไปที่โฟลเดอร์ {rel} แล้ว",
        steps=[f"workspace → {rel}"],
        fixed=True,
        next_action="rediscover",
    )


def _apply_node_fix(root: Path, error: str) -> Optional[Dict[str, Any]]:
    detected = workspace_preview._detect_unstarted(root)
    if not detected or detected.get("kind") != "node":
        return None
    cwd = Path(detected.get("cwd") or root)
    root_s = str(root.resolve())
    steps: List[str] = []

    missing_deps = not (cwd / "node_modules").is_dir() or bool(_JS_MISSING_RE.search(error))
    if missing_deps:
        steps.append("npm install")
        code, log = _run("npm install --no-audit --no-fund", cwd)
        if code != 0:
            return _result(
                root_s, "npm_install", "ติดตั้ง dependencies ไม่สำเร็จ", steps, False, "none",
                detail=f"npm install ล้มเหลว (exit {code})", log=log,
            )
        return _result(
            root_s, "npm_install", "ติดตั้ง dependencies ให้แล้ว", steps, True, "retry_start", log=log,
        )

    manifest = _read_manifest(cwd)
    scripts = manifest.get("scripts") or {}
    dist = cwd / "dist"
    needs_build = (
        "build" in scripts
        and "dev" not in scripts
        and ("start" in scripts or "preview" in scripts)
        and not dist.is_dir()
    )
    if needs_build:
        steps.append("npm run build")
        code, log = _run("npm run build", cwd)
        if code != 0:
            return _result(
                root_s, "npm_build", "build โปรเจกต์ไม่สำเร็จ", steps, False, "none",
                detail=f"npm run build ล้มเหลว (exit {code})", log=log,
            )
        return _result(
            root_s, "npm_build", "build โปรเจกต์ให้แล้ว", steps, True, "retry_start", log=log,
        )
    return None


def _apply_python_fix(root: Path, error: str) -> Optional[Dict[str, Any]]:
    detected = workspace_preview._detect_unstarted(root)
    if not detected or detected.get("kind") != "python":
        return None
    cwd = Path(detected.get("cwd") or root)
    root_s = str(root.resolve())
    python_bin = workspace_preview._resolve_python_binary(root)
    steps: List[str] = []

    req = None
    for base in (cwd, root):
        candidate = base / "requirements.txt"
        if candidate.is_file():
            req = candidate
            break
    if req is not None:
        cmd: Any = [python_bin, "-m", "pip", "install", "-r", str(req)]
        steps.append("pip install -r requirements.txt")
    elif _PY_MISSING_RE.search(error):
        match = _PY_MODULE_RE.search(error)
        if not match:
            return None
        module = match.group(1)
        package = _PIP_NAME_MAP.get(module, module)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", package):
            return None
        cmd = [python_bin, "-m", "pip", "install", package]
        steps.append(f"pip install {package}")
    else:
        return None

    code, log = _run(cmd, cwd)
    if code != 0:
        return _result(
            root_s, "pip_install", "ติดตั้ง dependencies ไม่สำเร็จ", steps, False, "none",
            detail=f"pip install ล้มเหลว (exit {code})", log=log,
        )
    return _result(
        root_s, "pip_install", "ติดตั้ง dependencies ให้แล้ว", steps, True, "retry_start", log=log,
    )


def _ai_prompt(root: str, request: AutoFixRequest) -> str:
    lines = [
        "ช่วยแก้ error ของ Preview ใน workspace นี้ให้หน่อย",
        f"workspace: {root}",
    ]
    if request.framework:
        lines.append(f"framework: {request.framework}")
    if request.kind:
        lines.append(f"kind: {request.kind}")
    lines.append(f"error: {_tail(request.error, 1500) or '(ไม่ทราบข้อความ error)'}")
    return "\n".join(lines)


@router.post(
    "/agent/workspace/preview/autofix",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
def preview_autofix(request: AutoFixRequest) -> Dict[str, Any]:
    """Diagnose a Preview error and apply the matching safe fix recipe."""
    root = get_settings().workspace_root.resolve()
    root_s = str(root)
    error = request.error or ""

    result: Optional[Dict[str, Any]] = None
    if workspace_preview._detect_unstarted(root) is None:
        result = _apply_subdir_fix(root)
    if result is None:
        result = _apply_node_fix(root, error)
    if result is None:
        result = _apply_python_fix(root, error)

    if result is None:
        result = _result(
            root_s,
            None,
            "ไม่พบวิธีแก้ที่รู้จักอัตโนมัติ",
            [],
            False,
            "none",
            detail="ลองกด \"ให้ AI ช่วยแก้\" เพื่อส่ง error และบริบทให้ agent ตรวจต่อ",
        )
    result["ai_prompt"] = _ai_prompt(result.get("workspace_root") or root_s, request)
    return result

"""Version status check & safe git-based updater for standalone installs."""
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
VERSION_FILE = REPO_ROOT / "VERSION"
CACHE_TTL_SEC = 600.0

_status_cache: Dict[str, Any] = {"ts": 0.0, "data": None}


def read_local_version() -> str:
    if VERSION_FILE.is_file():
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "0.0.0"
    return "0.0.0"


def _run_git(args: List[str], timeout: float = 20.0) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)


def _pick_remote() -> Tuple[Optional[str], List[str]]:
    code, out, _ = _run_git(["remote"])
    if code != 0 or not out:
        return None, []
    remotes = [line.strip() for line in out.splitlines() if line.strip()]
    if "origin" in remotes:
        return "origin", remotes
    if "upstream" in remotes:
        return "upstream", remotes
    return remotes[0], remotes


def _remote_branch(remote: str, current_branch: str) -> Optional[str]:
    for candidate in (current_branch, "main", "master"):
        if not candidate:
            continue
        code, _, _ = _run_git(["rev-parse", "--verify", f"{remote}/{candidate}"])
        if code == 0:
            return candidate
    return None


def get_update_status(refresh: bool = False) -> Dict[str, Any]:
    now = time.monotonic()
    if (
        not refresh
        and _status_cache["data"] is not None
        and (now - _status_cache["ts"]) < CACHE_TTL_SEC
    ):
        return _status_cache["data"]

    version = read_local_version()
    code, branch, _ = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch if code == 0 else "unknown"
    code, commit, _ = _run_git(["rev-parse", "--short", "HEAD"])
    commit = commit if code == 0 else "unknown"
    code, dirty_out, _ = _run_git(["status", "--porcelain"])
    is_dirty = bool(dirty_out) if code == 0 else False

    remote, remotes = _pick_remote()
    result: Dict[str, Any] = {
        "version": version,
        "branch": branch,
        "commit": commit,
        "dirty": is_dirty,
        "remote": remote,
        "remotes": remotes,
        "target_ref": None,
        "update_available": False,
        "commits_behind": 0,
        "latest_commit": None,
        "latest_version": version,
        "changelog": [],
        "error": None,
        "checked_at": int(time.time()),
    }

    if not remote:
        result["error"] = "No git remote configured yet."
        _status_cache.update({"ts": now, "data": result})
        return result

    if refresh:
        fcode, _, ferr = _run_git(["fetch", remote, "--quiet"], timeout=25.0)
        if fcode != 0:
            result["error"] = ferr or f"Failed to fetch {remote}"

    rbranch = _remote_branch(remote, branch)
    if not rbranch:
        if not result["error"]:
            result["error"] = f"Remote ref not found on '{remote}'. Run git fetch {remote}."
        _status_cache.update({"ts": now, "data": result})
        return result

    target_ref = f"{remote}/{rbranch}"
    result["target_ref"] = target_ref

    code, count_out, _ = _run_git(["rev-list", "--count", f"HEAD..{target_ref}"])
    if code == 0 and count_out.isdigit():
        behind = int(count_out)
        result["commits_behind"] = behind
        result["update_available"] = behind > 0

    code, latest_out, _ = _run_git(["rev-parse", "--short", target_ref])
    if code == 0:
        result["latest_commit"] = latest_out

    code, ver_out, _ = _run_git(["show", f"{target_ref}:VERSION"])
    if code == 0 and ver_out.strip():
        result["latest_version"] = ver_out.strip()

    if result["update_available"]:
        code, log_out, _ = _run_git(
            ["log", "--oneline", "-n", "10", f"HEAD..{target_ref}"]
        )
        if code == 0 and log_out:
            result["changelog"] = [line.strip() for line in log_out.splitlines() if line.strip()]

    _status_cache.update({"ts": now, "data": result})
    return result


def apply_update() -> Dict[str, Any]:
    """Pull fast-forward updates cleanly when the working tree is clean."""
    code, dirty_out, _ = _run_git(["status", "--porcelain"])
    if code != 0:
        return {
            "ok": False,
            "error": "Git is not available in this installation.",
            "log": "",
            "restart_required": False,
        }
    if dirty_out.strip():
        return {
            "ok": False,
            "error": "Working tree has local uncommitted changes. Commit or stash them before updating.",
            "log": dirty_out.strip(),
            "restart_required": False,
        }

    remote, _ = _pick_remote()
    if not remote:
        return {
            "ok": False,
            "error": "No git remote configured.",
            "log": "",
            "restart_required": False,
        }

    code, branch, _ = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    rbranch = _remote_branch(remote, branch if code == 0 else "")
    if not rbranch:
        return {
            "ok": False,
            "error": f"Could not find target branch on remote '{remote}'.",
            "log": "",
            "restart_required": False,
        }

    fcode, fout, ferr = _run_git(["fetch", remote], timeout=30.0)
    if fcode != 0:
        return {
            "ok": False,
            "error": ferr or f"git fetch {remote} failed.",
            "log": fout,
            "restart_required": False,
        }

    old_req = (
        (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        if (REPO_ROOT / "requirements.txt").is_file()
        else ""
    )

    pcode, pout, perr = _run_git(
        ["pull", "--ff-only", remote, rbranch], timeout=45.0
    )
    if pcode != 0:
        return {
            "ok": False,
            "error": perr or "Fast-forward update failed (history may have diverged).",
            "log": pout,
            "restart_required": False,
        }

    log_parts = [pout or "Already up to date."]

    new_req = (
        (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        if (REPO_ROOT / "requirements.txt").is_file()
        else ""
    )
    if new_req != old_req:
        try:
            pip_proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=120.0,
                check=False,
            )
            if pip_proc.returncode == 0:
                log_parts.append("Updated Python dependencies from requirements.txt.")
            else:
                log_parts.append(f"pip warning: {pip_proc.stderr.strip()[:300]}")
        except (OSError, subprocess.SubprocessError) as exc:
            log_parts.append(f"pip warning: {exc}")

    _status_cache.update({"ts": 0.0, "data": None})
    status = get_update_status(refresh=False)
    return {
        "ok": True,
        "updated_to": status.get("commit"),
        "version": status.get("version"),
        "restart_required": True,
        "log": "\n".join(part for part in log_parts if part),
    }

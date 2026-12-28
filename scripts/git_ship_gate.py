"""Deterministic, fail-fast Git & Release Gatekeeper for noneit-agent.

Usage:
    node scripts/run_py.js scripts/git_ship_gate.py --fast
    node scripts/run_py.js scripts/git_ship_gate.py --full
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CODE_EXTS = {".py", ".js", ".ts", ".tsx", ".css"}
EXEMPT_LONG_FILES = {"web/js/locales/en.js"}
LINE_LIMIT = 600
PERSONAL_PATH_RE = re.compile(r"c:[/\\]users[/\\]", re.IGNORECASE)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def cleanup_windows_nul(repo_root: Path) -> bool:
    """Safely remove a literal Windows `nul` artifact without touching other files."""
    if os.name != "nt":
        return False
    raw = str(repo_root.resolve())
    nul_path = Path(f"\\\\?\\{raw}\\nul")
    try:
        if nul_path.exists():
            os.unlink(nul_path)
            print(f"[gate] cleaned literal Windows artifact: {nul_path}")
            return True
    except OSError as exc:
        print(f"[gate] warn: could not remove {nul_path}: {exc}")
    return False


def tracked_files(repo_root: Path) -> list[str]:
    res = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return [line.strip().replace("\\", "/") for line in res.stdout.splitlines() if line.strip()]


def is_forbidden_path(rel: str) -> str | None:
    """Return a reason string if a tracked path violates hygiene/secret rules."""
    norm = rel.replace("\\", "/")
    base = Path(norm).name
    lower = norm.lower()
    lower_base = base.lower()

    if lower_base == ".env" or (lower_base.startswith(".env.") and not lower_base.endswith(".example")):
        return "real .env file tracked"
    if lower_base.endswith("node.env") and not lower_base.endswith(".example"):
        return "real *node.env file tracked"
    if lower_base == "private_ops.md":
        return "PRIVATE_OPS.md tracked"
    if lower.startswith("data/vault.json"):
        return "vault store/key file tracked"
    if lower.startswith("skills/zz-"):
        return "temporary test skill tracked"
    if lower.startswith("mobile/dist/"):
        return "mobile/dist build artifact tracked"
    if lower.startswith(".tmp/") or norm == ".tmp":
        return ".tmp artifact tracked"
    if lower.endswith(".log"):
        return "log file tracked"
    return None


def find_forbidden_files(repo_root: Path, files: list[str]) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    for rel in files:
        reason = is_forbidden_path(rel)
        if reason:
            hits.append((rel, reason))
    sj = repo_root / "session-joint.md"
    if "session-joint.md" in files and sj.is_file():
        text = sj.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(text.splitlines(), 1):
            if PERSONAL_PATH_RE.search(line):
                hits.append((f"session-joint.md:{idx}", "personal C:/Users/ path leaked"))
    return hits


def find_long_files(
    repo_root: Path,
    files: list[str],
    limit: int = LINE_LIMIT,
    exempt: set[str] | None = None,
) -> tuple[int, list[tuple[int, str]]]:
    skip = EXEMPT_LONG_FILES if exempt is None else exempt
    checked = 0
    violations: list[tuple[int, str]] = []
    for rel in files:
        if rel in skip or Path(rel).suffix not in CODE_EXTS:
            continue
        path = repo_root / rel
        if not path.is_file():
            continue
        checked += 1
        lines = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        if lines >= limit:
            violations.append((lines, rel))
    violations.sort(reverse=True)
    return checked, violations


def run_step(label: str, cmd: list[str], cwd: Path) -> bool:
    exe = shutil.which(cmd[0]) or cmd[0]
    full_cmd = [exe, *cmd[1:]]
    print(f"[gate] RUN {label}: {' '.join(cmd)}")
    res = subprocess.run(full_cmd, cwd=cwd)
    if res.returncode != 0:
        print(f"[gate] FAIL {label} (exit {res.returncode})")
        return False
    print(f"[gate] PASS {label}")
    return True


def run_gate(repo_root: Path, full: bool = False) -> int:
    # a) Windows `nul` artifact cleanup (never touch other untracked files)
    cleanup_windows_nul(repo_root)

    # b) Forbidden tracked file & secret leak radar
    files = tracked_files(repo_root)
    forbidden = find_forbidden_files(repo_root, files)
    if forbidden:
        print("[gate] FAIL forbidden tracked files / leaks:")
        for rel, reason in forbidden:
            print(f"  - {rel}: {reason}")
        return 1
    print(f"[gate] PASS forbidden file radar ({len(files)} tracked files)")

    # c) Repo-wide < 600 lines ceiling
    checked, violations = find_long_files(repo_root, files)
    if violations:
        print(f"[gate] FAIL line-count ceiling (>= {LINE_LIMIT} lines):")
        for count, rel in violations:
            print(f"  - {count} {rel}")
        return 1
    print(f"[gate] PASS line-count ceiling ({checked} code/CSS files < {LINE_LIMIT} lines)")

    # d) Version parity & fast lint
    if not run_step("version:check", ["node", "scripts/version_sync.js", "--check"], repo_root):
        return 1
    if shutil.which("ruff"):
        if not run_step("ruff check par", ["ruff", "check", "par"], repo_root):
            return 1
    else:
        print("[gate] SKIP ruff check par (ruff not installed)")

    # e) Full cross-stack suites
    if full:
        steps = [
            ("pytest", [sys.executable, "-m", "pytest", "-q"]),
            ("desktop:check", ["npm", "--prefix", "desktop", "run", "check"]),
            ("desktop:test", ["npm", "--prefix", "desktop", "test"]),
            ("mobile:typecheck", ["npm", "--prefix", "mobile", "run", "typecheck"]),
            ("mobile:test", ["npm", "--prefix", "mobile", "test", "--", "--ci"]),
        ]
        for label, cmd in steps:
            if not run_step(label, cmd, repo_root):
                return 1

    mode = "FULL" if full else "FAST"
    print(f"[gate] ALL GATES PASSED ({mode})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic Git & Release Gatekeeper")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--fast", action="store_true", help="Hygiene, <600 lines, version, ruff")
    group.add_argument("--full", action="store_true", help="All fast checks + cross-stack tests")
    parser.add_argument("--repo", type=Path, default=ROOT, help="Repository root path")
    args = parser.parse_args(argv)
    return run_gate(args.repo.resolve(), full=bool(args.full))


if __name__ == "__main__":
    raise SystemExit(main())

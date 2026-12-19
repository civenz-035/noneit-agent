#!/usr/bin/env python3
"""Maintainer sync tool: pull updates from the main personal-agent repo.

Usage:
    python scripts/sync_upstream.py --check
    python scripts/sync_upstream.py --merge
    python scripts/sync_upstream.py --merge --bump patch
"""
import argparse
from pathlib import Path
import subprocess
import sys
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = REPO_ROOT / "VERSION"
DEFAULT_REMOTE = "upstream"
DEFAULT_BRANCH = "master"


def run_git(args: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def bump_version(level: str) -> str:
    raw = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.is_file() else "0.1.0"
    parts = [int(p) for p in raw.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    if level == "major":
        parts = [parts[0] + 1, 0, 0]
    elif level == "minor":
        parts = [parts[0], parts[1] + 1, 0]
    else:
        parts = [parts[0], parts[1], parts[2] + 1]
    new_ver = ".".join(str(p) for p in parts)
    VERSION_FILE.write_text(new_ver + "\n", encoding="utf-8")
    return new_ver


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync noneit-agent with upstream personal-agent.")
    parser.add_argument("--remote", default=DEFAULT_REMOTE, help="Upstream git remote name")
    parser.add_argument("--branch", default=DEFAULT_BRANCH, help="Upstream branch name")
    parser.add_argument("--check", action="store_true", help="Only fetch and show new commits")
    parser.add_argument("--merge", action="store_true", help="Merge upstream changes into current branch")
    parser.add_argument("--bump", choices=("patch", "minor", "major"), help="Bump VERSION after merge")
    args = parser.parse_args()

    print(f"[sync] Fetching {args.remote}/{args.branch}...")
    code, _, err = run_git(["fetch", args.remote, args.branch])
    if code != 0:
        print(f"[sync] ERROR: git fetch failed: {err}", file=sys.stderr)
        return 1

    ref = f"{args.remote}/{args.branch}"
    code, count_out, _ = run_git(["rev-list", "--count", f"HEAD..{ref}"])
    behind = int(count_out) if code == 0 and count_out.isdigit() else 0

    if behind == 0:
        print(f"[sync] Already up to date with {ref}.")
        return 0

    _, log_out, _ = run_git(["log", "--oneline", f"HEAD..{ref}"])
    print(f"[sync] {behind} new commit(s) available from {ref}:")
    print(log_out)

    if args.check or not args.merge:
        print("\n[sync] Run with --merge to apply these updates.")
        return 0

    _, dirty, _ = run_git(["status", "--porcelain"])
    if dirty:
        print("[sync] ERROR: Working tree is dirty. Commit or stash changes first.", file=sys.stderr)
        return 2

    print(f"\n[sync] Merging {ref} (no-edit)...")
    mcode, mout, merr = run_git(["merge", "--no-edit", ref])
    if mcode != 0:
        print("[sync] CONFLICT during merge. Resolve conflicts, then commit:", file=sys.stderr)
        print(mout or merr, file=sys.stderr)
        return 3

    print(mout or "[sync] Merge completed.")

    if args.bump:
        new_ver = bump_version(args.bump)
        run_git(["add", "VERSION"])
        run_git(["commit", "-m", f"chore(release): bump version to {new_ver}"])
        print(f"[sync] Bumped VERSION to {new_ver} and committed.")

    print("[sync] Next steps: run `python -m pytest -q`, verify UI, then `git push origin`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

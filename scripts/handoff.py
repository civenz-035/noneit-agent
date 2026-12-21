"""Refresh the mechanical facts block in session-joint.md.

The handoff document has one auto-generated block (between the HANDOFF:FACTS
markers) and human-written sections around it. This script keeps the block
honest so a fresh session never reads a stale commit hash or date.

Usage:
    python scripts/handoff.py            # print the facts block
    python scripts/handoff.py --write    # rewrite the block in session-joint.md
    python scripts/handoff.py --check    # exit 1 when the block is stale
    python scripts/handoff.py --tests    # include a pytest count (slower)
"""
import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "session-joint.md"
START = "<!-- HANDOFF:FACTS:START -->"
END = "<!-- HANDOFF:FACTS:END -->"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def run(*args: str) -> str:
    result = subprocess.run(
        args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return (result.stdout or result.stderr or "").strip()


def git_facts() -> dict:
    head = run("git", "rev-parse", "--short", "HEAD") or "unknown"
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    status = run("git", "status", "--porcelain")
    dirty_lines = [
        line
        for line in status.splitlines()
        if line.strip() and "session-joint.md" not in line
    ]
    last_subject = run("git", "log", "-1", "--pretty=%s")
    return {
        "head": head,
        "branch": branch,
        "dirty": len(dirty_lines),
        "last_subject": last_subject,
    }


def recent_commits(limit: int = 10) -> list[str]:
    output = run("git", "log", f"-{limit}", "--pretty=%h")
    return [line.strip() for line in output.splitlines() if line.strip()]


def _format_test_counts(total: int, failures: int, errors: int, skipped: int) -> str:
    passed = max(0, total - failures - errors - skipped)
    parts = [f"{passed} passed"]
    if failures:
        parts.append(f"{failures} failed")
    if errors:
        parts.append(f"{errors} errors")
    if skipped:
        parts.append(f"{skipped} skipped")
    return ", ".join(parts)


def test_facts() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:warnings",
                f"--junitxml={report}",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if report.exists():
            try:
                suite = ET.parse(report).getroot().find("testsuite")
                if suite is not None:
                    total = int(suite.get("tests", "0"))
                    failures = int(suite.get("failures", "0"))
                    errors = int(suite.get("errors", "0"))
                    skipped = int(suite.get("skipped", "0"))
                    return _format_test_counts(total, failures, errors, skipped)
            except ET.ParseError:
                pass
    return "FAILED — fix before closing session" if result.returncode else "unknown"


def build_block(with_tests: bool) -> str:
    facts = git_facts()
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    lines = [
        START,
        f"> **Updated:** {now} · commit `{facts['head']}` ({facts['branch']})",
        f"> **Dirty files:** {facts['dirty']} · **Last commit:** {facts['last_subject']}",
    ]
    if with_tests:
        lines.append(f"> **Tests:** {test_facts()}")
    else:
        lines.append("> **Tests:** (run `python scripts/handoff.py --write --tests` to update)")
    lines.append(END)
    return "\n".join(lines)


def read_doc() -> str:
    return DOC.read_text(encoding="utf-8") if DOC.exists() else ""


def stored_block(doc: str) -> str:
    match = re.search(re.escape(START) + r"[\s\S]*?" + re.escape(END), doc)
    return match.group(0) if match else ""


def write_block(block: str) -> None:
    doc = read_doc()
    current = stored_block(doc)
    if current:
        doc = doc.replace(current, block, 1)
    elif "\n\n" in doc:
        doc = doc.replace("\n\n", f"\n\n{block}\n\n", 1)
    elif doc:
        doc = f"{doc.rstrip()}\n\n{block}\n"
    else:
        doc = f"# Session Joint — Handoff for the Next Agent\n\n{block}\n"
    DOC.write_text(doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh session-joint.md facts")
    parser.add_argument("--write", action="store_true", help="rewrite the facts block")
    parser.add_argument("--check", action="store_true", help="fail when the block is stale")
    parser.add_argument("--tests", action="store_true", help="include pytest results")
    args = parser.parse_args()

    if args.write:
        block = build_block(args.tests)
        write_block(block)
        print(block)
        print(f"\nupdated {DOC}")
        return 0

    if args.check:
        doc = read_doc()
        current = stored_block(doc)
        if not current:
            print("FAIL: session-joint.md has no HANDOFF:FACTS block")
            return 1
        known = recent_commits(10)
        commit = ""
        for item in known:
            if f"`{item}`" in current or re.search(rf"\b{re.escape(item)}\b", current):
                commit = item
                break
        if not commit:
            print("FAIL: handoff block is stale (commit not in the last 10 commits)")
            print("Run: python scripts/handoff.py --write --tests")
            return 1
        if commit != known[0]:
            behind = known.index(commit)
            print(f"OK: block at {commit}, HEAD {known[0]} ({behind} commit behind)")
        else:
            print(f"OK: handoff block matches commit {commit}")
        return 0

    print(build_block(args.tests))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

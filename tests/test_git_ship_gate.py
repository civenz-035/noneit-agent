"""Unit tests for scripts/git_ship_gate.py."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import git_ship_gate as gate  # noqa: E402


def _init_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)


def test_forbidden_path_radar_flags_secrets_and_artifacts():
    bad = [
        ".env",
        ".env.local",
        "office.node.env",
        "PRIVATE_OPS.md",
        "data/vault.json",
        "data/vault.json.key",
        "skills/zz-browser-test/SKILL.md",
        "mobile/dist/index.html",
        ".tmp/handoffs/report.md",
        "app/server.log",
    ]
    for path in bad:
        assert gate.is_forbidden_path(path) is not None, f"expected forbidden: {path}"

    allowed = [
        ".env.example",
        "local.node.env.example",
        "skills/civil-calc/SKILL.md",
        "data/.gitkeep",
        "web/js/app.js",
        "README.md",
    ]
    for path in allowed:
        assert gate.is_forbidden_path(path) is None, f"expected allowed: {path}"


def test_personal_path_in_session_joint_is_flagged(tmp_path: Path):
    sj = tmp_path / "session-joint.md"
    sj.write_text("See C:/Users/Alice/secret.txt for details\n", encoding="utf-8")
    hits = gate.find_forbidden_files(tmp_path, ["session-joint.md"])
    assert len(hits) == 1
    assert hits[0][0] == "session-joint.md:1"

    sj.write_text("Clean handoff note with no personal paths.\n", encoding="utf-8")
    assert gate.find_forbidden_files(tmp_path, ["session-joint.md"]) == []


def test_line_count_ceiling_enforced_and_exemptions_respected(tmp_path: Path):
    short_py = tmp_path / "ok.py"
    short_py.write_text("x = 1\n" * 599, encoding="utf-8")

    long_py = tmp_path / "too_long.py"
    long_py.write_text("x = 1\n" * 600, encoding="utf-8")

    locale = tmp_path / "web" / "js" / "locales" / "en.js"
    locale.parent.mkdir(parents=True)
    locale.write_text("export default {};\n" * 900, encoding="utf-8")

    checked, violations = gate.find_long_files(
        tmp_path,
        ["ok.py", "too_long.py", "web/js/locales/en.js"],
    )
    assert checked == 2
    assert violations == [(600, "too_long.py")]


def test_fast_mode_passes_on_live_repo():
    assert gate.main(["--fast"]) == 0

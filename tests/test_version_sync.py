"""Version SSOT tests: VERSION file is valid and every manifest matches it."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def read_version() -> str:
    raw = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert SEMVER.match(raw), f"VERSION is not SemVer: {raw!r}"
    return raw


def json_versions():
    for rel in ("package.json", "desktop/package.json", "mobile/package.json", "tools/ui-comments/package.json"):
        path = ROOT / rel
        if path.exists():
            yield rel, json.loads(path.read_text(encoding="utf-8"))["version"]


def test_version_file_is_semver():
    assert read_version() == read_version()  # stable read


def test_package_json_versions_match_version_file():
    version = read_version()
    for rel, found in json_versions():
        assert found == version, f"{rel}: {found} != VERSION {version}"


def test_expo_version_matches_version_file():
    app_json = json.loads((ROOT / "mobile" / "app.json").read_text(encoding="utf-8"))
    assert app_json["expo"]["version"] == read_version()


def test_pyproject_version_matches_version_file():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    assert m, "pyproject.toml has no [project] version"
    assert m.group(1) == read_version()


def test_par_dunder_version_matches_version_file():
    text = (ROOT / "par" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    assert m, "par/__init__.py has no __version__"
    assert m.group(1) == read_version()


def test_health_route_reports_version_file():
    sys.path.insert(0, str(ROOT))
    from app.core.version_info import app_version

    assert app_version() == read_version()


def test_sync_script_check_passes():
    node = _node()
    result = subprocess.run([node, str(ROOT / "scripts" / "version_sync.js"), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, f"version:check failed:\n{result.stdout}\n{result.stderr}"


def _node() -> str:
    node = subprocess.run(["bash", "-lc", "command -v node"], capture_output=True, text=True).stdout.strip()
    assert node, "node not found for version_sync.js check"
    return node

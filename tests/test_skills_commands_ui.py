"""Tests for Skills & Commands UI wiring, import preview, and slash sync."""
import re
from pathlib import Path

import pytest


# ------------------------------------------------------- static file checks
def test_index_html_wires_commands_js_and_css():
    """index.html must link settings_commands.js and CSS."""
    index_path = Path(__file__).resolve().parent.parent / "web" / "index.html"
    content = index_path.read_text(encoding="utf-8")

    assert "settings_commands.js" in content, "Missing settings_commands.js"
    assert "settings_commands.css" in content, "Missing settings_commands.css"
    assert 'data-settings-tab="commands"' in content, "Missing commands tab"
    assert 'data-settings-pane="commands"' in content, "Missing commands pane"


def test_composer_js_references_skills_and_par_commands_updated():
    """composer.js must include skills and listen for par:commands-updated."""
    composer_path = Path(__file__).resolve().parent.parent / "web" / "js" / "composer.js"
    content = composer_path.read_text(encoding="utf-8")

    assert "data.skills" in content, "Missing skills in /api/commands handling"
    assert "par:commands-updated" in content, "Missing par:commands-updated listener"


def test_all_css_font_sizes_at_least_12px():
    """All CSS font-size values must be >= 12px for accessibility."""
    css_dir = Path(__file__).resolve().parent.parent / "web" / "css"
    font_size_pattern = re.compile(r"font-size\s*:\s*([\d.]+)\s*px")
    violations = []

    for css_file in css_dir.glob("*.css"):
        content = css_file.read_text(encoding="utf-8")
        for match in font_size_pattern.finditer(content):
            size = float(match.group(1))
            if size < 12:
                violations.append(f"{css_file.name}: {match.group(0)}")

    assert not violations, "Font sizes < 12px found:\n" + "\n".join(violations[:10])


def test_en_js_contains_commands_strings():
    """English locale must contain new Commands UI strings."""
    en_path = Path(__file__).resolve().parent.parent / "web" / "js" / "locales" / "en.js"
    content = en_path.read_text(encoding="utf-8")

    required_keys = [
        "Commands",
        "Create Command",
        "Import File",
        "Template",
        "Import",
    ]
    for key in required_keys:
        assert key in content, f"Missing English string: {key}"


def test_settings_commands_js_exists_and_under_600_lines():
    """settings_commands.js must exist and be under 600 lines."""
    js_path = (
        Path(__file__).resolve().parent.parent
        / "web"
        / "js"
        / "settings_commands.js"
    )
    assert js_path.is_file(), "settings_commands.js not found"
    lines = len(js_path.read_text(encoding="utf-8").splitlines())
    assert lines < 600, f"settings_commands.js has {lines} lines (max 599)"


def test_settings_commands_css_exists_and_under_400_lines():
    """settings_commands.css must exist and be under 400 lines."""
    css_path = (
        Path(__file__).resolve().parent.parent
        / "web"
        / "css"
        / "settings_commands.css"
    )
    assert css_path.is_file(), "settings_commands.css not found"
    lines = len(css_path.read_text(encoding="utf-8").splitlines())
    assert lines < 400, f"settings_commands.css has {lines} lines (max 399)"

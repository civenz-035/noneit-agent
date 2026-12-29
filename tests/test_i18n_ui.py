"""UI i18n: Thai/English dictionaries, the language selector, and parity.

The UI ships Thai as the source language with an English dictionary keyed by
the Thai string, so a missing translation falls back to Thai instead of a raw
key. These tests make sure the selector and both scripts are served and that
every translatable string we ship has an English entry.
"""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

WEB = Path(__file__).resolve().parents[1] / "web"
EN_DICT = WEB / "js" / "locales" / "en.js"


def _english_keys() -> set:
    source = EN_DICT.read_text(encoding="utf-8")
    keys = set()
    for match in re.finditer(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', source, re.MULTILINE):
        keys.add(match.group(1).replace("\\\\", "\\"))
    return keys


def test_i18n_assets_are_served():
    for path in ("/ui/js/i18n.js", "/ui/js/locales/en.js", "/ui/js/theme.js"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text.strip(), path


def test_index_loads_dictionaries_before_theme():
    html = client.get("/ui/").text
    assert "/ui/js/locales/en.js" in html
    assert "/ui/js/i18n.js" in html
    assert html.index("/ui/js/locales/en.js") < html.index("/ui/js/i18n.js")
    assert html.index("/ui/js/i18n.js") < html.index("/ui/js/theme.js")


def test_language_selector_offers_thai_and_english():
    html = client.get("/ui/").text
    assert 'id="lang-select"' in html
    assert 'data-lang="th"' in html
    assert 'data-lang="en"' in html
    assert "Thai" in client.get("/ui/js/locales/en.js").text


def test_mobile_composer_pickers_keep_compact_button_layout():
    css = (WEB / "css" / "composer_mode.css").read_text(encoding="utf-8")
    html = client.get("/ui/").text
    assert "@media (max-width: 560px)" in css
    assert "flex-wrap: wrap" in css
    # Responsive compact composer: wraps cleanly on narrow phones so right actions never overlap pickers.
    assert "margin-left: auto" in css
    assert ".composer-left" in css
    assert ".composer-right" in css
    assert "menu-wrap:has(#mode-menu)" in css
    assert "menu-wrap:has(#worker-menu)" in css
    assert 'id="mode-picker"' in html
    assert 'id="mode-label"' in html
    assert 'id="worker-picker"' in html
    assert 'id="worker-label"' in html
    assert "#mode-label" in css
    assert "#worker-label" in css
    assert "pointer-events: none" in css


def test_tools_and_ssh_servers_are_available_in_settings():
    html = client.get("/ui/").text
    assert 'id="ssh-settings-btn"' not in html
    assert 'id="settings-btn"' in html
    assert 'data-settings-tab="tools"' in html
    assert 'data-settings-pane="tools"' in html
    assert 'data-settings-tab="nodes"' in html
    assert 'data-settings-pane="nodes"' in html
    assert 'id="tool-list"' in html
    assert 'id="tools-btn"' not in html
    assert 'id="tools-menu"' not in html

    app_js = client.get("/ui/js/app.js").text
    assert "ssh-settings-btn" not in app_js


def test_i18n_engine_persists_choice_and_sets_html_lang():
    js = client.get("/ui/js/i18n.js").text
    assert "par_ui_prefs" in js
    assert "par:langchange" in js
    assert "root.lang = current" in js
    assert "navigator.language" in js


def test_every_data_i18n_attribute_has_an_english_entry():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-placeholder|-title|-aria-label)?="([^"]+)"', html))
    missing = sorted(key for key in keys if key not in _english_keys())
    assert not missing, f"no English translation for: {missing}"


def test_every_single_line_t_call_has_an_english_entry():
    keys = _english_keys()
    missing = []
    for path in sorted((WEB / "js").glob("*.js")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "window.PARI18n.t" in line:
                continue
            for match in re.finditer(r'\bt\(\s*"((?:[^"\\]|\\.)*)"', line):
                key = match.group(1)
                if key not in keys:
                    missing.append(f"{path.name}:{number}: {key}")
    assert not missing, "missing English entries: " + "; ".join(missing)

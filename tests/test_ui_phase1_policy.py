"""UI policy regression tests for the Phase 1 accessibility and type pass."""
import pathlib
import re

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
CSS = WEB / "css"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def test_no_css_font_below_12px():
    offenders = []
    for path in sorted(CSS.glob("*.css")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"font-size:\s*(\d+(?:\.\d+)?)px", text):
            if float(match.group(1)) < 12:
                offenders.append(f"{path.name}:{match.group(0)}")
    assert offenders == []


def test_settings_tabs_wrap_on_mobile():
    css = (CSS / "settings.css").read_text(encoding="utf-8")
    media = css[css.index("@media (max-width: 640px)"):]
    assert "flex-wrap: wrap" in media
    assert "overflow-x: visible" in media


def test_faint_token_contrast_floor():
    css = (CSS / "app.css").read_text(encoding="utf-8")
    assert "--faint: #8f8f8f" in css


def test_workspace_resizer_is_separator_inside_pane_with_values():
    pane = INDEX[INDEX.index('id="workspace-pane"'):]
    resizer = pane[pane.index('id="workspace-resizer"'):pane.index("</div>")]
    assert 'role="separator"' in resizer
    for attr in ("aria-valuemin", "aria-valuemax", "aria-valuenow"):
        assert attr in resizer
    assert INDEX.index('id="workspace-resizer"') > INDEX.index('id="workspace-pane"')


def test_workspace_tabs_use_valid_button_group():
    js = (WEB / "js" / "workspace.js").read_text(encoding="utf-8")
    assert 'id="workspace-tabs" role="group"' in INDEX
    assert 'setAttribute("role", "tab")' not in js
    assert 'setAttribute("aria-selected"' not in js
    assert 'setAttribute("aria-pressed"' in js


def test_prompt_has_no_disallowed_aria_expanded():
    composer = (WEB / "js" / "composer.js").read_text(encoding="utf-8")
    prompt = INDEX[INDEX.index('id="prompt"'):INDEX.index("</textarea>")]
    assert "aria-expanded" not in prompt
    assert 'prompt.setAttribute("aria-expanded"' not in composer


def test_main_has_top_level_heading_and_sr_only_utility():
    css = (CSS / "app.css").read_text(encoding="utf-8")
    assert ".sr-only {" in css
    assert '<h1 class="sr-only">NoneIT Agent</h1>' in INDEX


def test_settings_modal_marks_background_inert():
    js = (WEB / "js" / "settings.js").read_text(encoding="utf-8")
    assert "function setBackgroundInert" in js
    assert 'el.setAttribute("inert", "")' in js
    assert 'el.setAttribute("aria-hidden", "true")' in js
    assert "setBackgroundInert(modal, true)" in js
    assert "setBackgroundInert(modal, false)" in js

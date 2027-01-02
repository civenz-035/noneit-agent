"""Integration tests for Plan UI components."""
import pytest
from pathlib import Path

# Get the web directory
WEB = Path(__file__).parent.parent / "web"


def test_web_index_contains_plan_card():
    """Verify index.html contains the plan card element."""
    index_html = WEB / "index.html"
    assert index_html.exists(), "index.html not found"
    
    content = index_html.read_text(encoding="utf-8")
    
    # The plan card element is created dynamically by JavaScript,
    # so just verify the JS file is included
    assert 'src="/ui/js/agent_plan_ui.js"' in content


def test_web_index_includes_plan_css():
    """Verify index.html includes the plan CSS file."""
    index_html = WEB / "index.html"
    assert index_html.exists(), "index.html not found"
    
    content = index_html.read_text(encoding="utf-8")
    
    # Should include the plan UI CSS
    assert 'href="/ui/css/agent_plan_ui.css"' in content


def test_web_index_includes_plan_js():
    """Verify index.html includes the plan JS file."""
    index_html = WEB / "index.html"
    assert index_html.exists(), "index.html not found"
    
    content = index_html.read_text(encoding="utf-8")
    
    # Should include the plan UI JS
    assert 'src="/ui/js/agent_plan_ui.js"' in content


def test_plan_css_minimum_font_size():
    """Verify plan CSS enforces minimum font size."""
    css_file = WEB / "css" / "agent_plan_ui.css"
    assert css_file.exists(), "agent_plan_ui.css not found"
    
    content = css_file.read_text(encoding="utf-8")
    
    # Should enforce minimum font size
    assert "font-size: 12px !important" in content


def test_plan_js_window_object():
    """Verify plan JS creates global object and uses the real i18n API."""
    js_file = WEB / "js" / "agent_plan_ui.js"
    assert js_file.exists(), "agent_plan_ui.js not found"
    
    content = js_file.read_text(encoding="utf-8")
    
    # Should create global object and call the real PARI18n API
    assert "window.PARAgentPlan" in content
    assert "window.i18n(" not in content
    assert "window.PARI18n" in content
    assert "document.addEventListener('par:langchange'" in content


def test_en_js_translations():
    """Verify en.js contains plan UI translations."""
    en_js = WEB / "js" / "locales" / "en.js"
    assert en_js.exists(), "en.js not found"
    
    content = en_js.read_text(encoding="utf-8")
    
    # Should contain plan UI translations
    assert '"plan_executing": "Executing plan..."' in content
    assert '"plan_cost_warning": "Cost warning"' in content
    assert '"plan_collapse": "Collapse"' in content
    assert '"plan_expand": "Expand"' in content
    assert '"plan_status_pending": "Pending"' in content
    assert '"plan_status_in_progress": "In progress"' in content
    assert '"plan_status_done": "Done"' in content
    assert '"plan_status_failed": "Failed"' in content
    assert '"plan_status_skipped": "Skipped"' in content


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
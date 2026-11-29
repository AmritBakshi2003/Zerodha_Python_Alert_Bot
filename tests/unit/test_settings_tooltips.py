"""Settings hover hints: show on hover, hide when the pointer leaves."""

from __future__ import annotations

from pathlib import Path

STATIC = Path("src/kite_alerts/ui/static")


def test_tooltip_element_exists() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="ui-tooltip"' in html
    assert 'role="tooltip"' in html
    assert "hidden" in html


def test_settings_fields_and_actions_have_tips() -> None:
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    assert "dataset.tip" in js
    assert "attachTooltips" in js
    assert "tipForField" in js
    assert "tipForAction" in js
    assert "Puts this field back to its default" in js
    assert "Removes the saved secret" in js


def test_tooltip_module_hides_on_mouseleave() -> None:
    js = (STATIC / "tooltip.js").read_text(encoding="utf-8")
    assert "mouseover" in js
    assert "mouseout" in js
    assert "pointer-events: none" in js or "pointerEvents" in js


def test_css_styles_the_tooltip() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".ui-tooltip" in css

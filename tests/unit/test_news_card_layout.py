"""UI truth: news cards put the headline first and label source trust honestly."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "kite_alerts" / "ui" / "static"


def test_headline_gets_its_own_line_and_details_follow() -> None:
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'make("div", "news-meta")' in js
    assert js.index("appendChild(headline)") < js.index("appendChild(meta)")
    assert ".news-meta {" in css
    assert ".news-item {\n  display: block;" in css


def test_trust_is_labelled_as_an_authenticity_check_with_a_percentage() -> None:
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"Authenticity: " +' in js
    assert '+ " " + (item.score || 0) + "%"' in js

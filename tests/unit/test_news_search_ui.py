"""UI truth: dashboard search bar, curated presets and read-through cache."""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "kite_alerts" / "ui" / "static"


def test_dashboard_has_search_and_preset_controls() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for control in ("news-search", "news-search-presets", "news-cache-dashboard-status"):
        assert f'id="{control}"' in html


def test_app_uses_the_pure_cache_and_search_helpers() -> None:
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for helper in ("filterNews", "mergeCache", "pruneCache", "cacheKey", "SEARCH_PRESETS"):
        assert helper in js
    assert 'from "./news_cache.js"' in js
    assert "newsQuery" in js
    assert "localStorage" in js


def test_search_and_presets_are_styled() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".news-search {" in css
    assert ".news-preset {" in css

"""UI truth: Settings owns browser news-cache retention and manual clearing."""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "kite_alerts" / "ui" / "static"


def test_settings_has_a_news_cache_panel() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for control in (
        "news-cache-panel",
        "news-cache-retention",
        "news-cache-custom-days",
        "news-cache-clear",
        "news-cache-settings-status",
    ):
        assert f'id="{control}"' in html


def test_settings_wires_retention_presets_and_clear() -> None:
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    for helper in ("RETENTION_PRESETS", "retentionKey", "cacheKey", "normalizeRetention"):
        assert helper in js
    assert 'from "./news_cache.js"' in js
    assert "localStorage.removeItem" in js
    assert "initNewsCache" in js

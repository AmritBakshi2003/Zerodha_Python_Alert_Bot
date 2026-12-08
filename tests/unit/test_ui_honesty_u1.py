"""U1: data-honesty UI guards — unique ids, badge ageing, honest PNG export."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "kite_alerts" / "ui" / "static"


def test_every_dom_id_is_unique() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    # Match real id attributes only: ``data-help-id="..."`` is not an element id
    # and must not be counted as a duplicate.
    ids = re.findall(r'(?<![\w-])id="([^"]+)"', html)
    duplicates = [name for name, count in Counter(ids).items() if count > 1]
    assert not duplicates, f"duplicate DOM ids: {duplicates}"


def test_dashboard_and_settings_have_distinct_cache_status_ids() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="news-cache-dashboard-status"' in html
    assert 'id="news-cache-settings-status"' in html
    assert 'id="news-cache-status"' not in html

    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    assert 'byId("news-cache-settings-status")' in js
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'byId("news-cache-dashboard-status")' in app


def test_live_badge_is_recomputed_on_a_periodic_timer() -> None:
    js = (STATIC / "chart.js").read_text(encoding="utf-8")
    timers = js[js.index("function startTimers()") :]
    assert "badgeTimer" in timers
    assert "updateLiveBadge" in timers
    assert "10000" in timers or "FRESH_TICK_SECONDS" in timers


def test_png_export_uses_the_visible_badge_and_clips_safely() -> None:
    js = (STATIC / "chart.js").read_text(encoding="utf-8")
    export = js[
        js.index("function exportPng()") : js.index("function applyPreferencesToControls()")
    ]
    assert 'byId("chart-badge").dataset.badge' in export or "badgeState(" in export
    assert "state.payload.badge" not in export
    assert "Math.max(14, canvas.width - 420)" in export

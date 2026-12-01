"""Static guarantees for labelled multi-source alerts on every UI surface."""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"
ROOT = Path(kite_alerts.__file__).resolve().parents[2]


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


class TestMultiSourceStaticTruth:
    def test_every_alert_row_carries_a_source_badge(self) -> None:
        dom = read("dom.js")
        assert "if (item.badge)" in dom
        assert "source.dataset.badge = item.badge" in dom
        assert "source.title = item.market || item.source" in dom

    def test_dashboard_separates_bot_history_from_labelled_market_signals(self) -> None:
        app = read("app.js")
        assert '"/api/ui-alerts/today?"' in app
        assert '"/api/alerts/history?"' in app
        assert "historyState.source" in app
        bot = app.split("async function refreshBotAlerts", 1)[1].split("/* Area 2", 1)[0]
        assert '"/api/ui-alerts/today?"' not in bot

    def test_alerts_page_offers_a_source_filter_and_column(self) -> None:
        html = read("index.html")
        assert 'id="history-source"' in html
        assert "Source / market" in html
        assert "last two days" in html.lower()

    def test_chart_overlay_uses_the_marker_endpoint(self) -> None:
        chart = read("chart.js")
        assert "loadAlertMarkers" in chart
        assert '"/api/chart/alerts?"' in chart
        assert "setMarkers(markers)" in chart

    def test_settings_shows_active_sources(self) -> None:
        html = read("index.html")
        app = read("app.js")
        assert 'id="alert-sources-note"' in html
        assert "data.alert_sources" in app
        assert "KITE_ALERTS_ALERT_SOURCES" in app

    def test_in_app_notifications_are_limited_to_selected_sources(self) -> None:
        html = read("index.html")
        app = read("app.js")
        assert 'id="alert-toast"' in html
        assert "notifySources.indexOf(item.source)" in app
        assert "seenAlertKeys" in app

    def test_repo_rule_allows_opt_in_only(self) -> None:
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        assert "only if the user asked for it" in agents.lower()

"""The Chart Watchlist and Prediction Signals blocks left the dashboard.

They are being rebuilt elsewhere, so this file pins two things:

* the dashboard no longer ships the chart grid, the ``+``/Q&A dialogs or the
  three prediction columns (markup, JavaScript and CSS);
* the backend that fed them stays put: ``/api/dashboard/hero`` and
  ``/api/chart/*`` keep working for the future home of those blocks.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"
PACKAGE = Path(kite_alerts.__file__).parent

REMOVED_IDS = (
    "chart-grid-section",
    "chart-grid",
    "chart-grid-empty",
    "chart-add-btn",
    "dashboard-hero",
    "dashboard-hero-title",
    "sector-radar",
    "sector-items",
    "sector-empty",
    "watchlist-picks",
    "picks-items",
    "picks-empty",
    "eod-projection",
    "projection-items",
    "projection-empty",
)

REMOVED_TEXT = (
    "Chart Watchlist",
    "Prediction Signals",
    "Sector &amp; Investment Scope",
    "High-Potential Watchlist Picks",
    "EOD Projected Point Move",
    "No charts yet",
    "No sector sentiment yet",
    "No watchlist picks yet",
    "No EOD projection yet",
)

REMOVED_JS = (
    "refreshDashboardHero",
    "renderDashboardHero",
    "openChartAddDialog",
    "openQADialog",
    "bindChartGrid",
    "syncChartGridEmpty",
    "chart-add",
    "/api/dashboard/hero",
)

REMOVED_CSS = (
    ".chart-grid",
    ".chart-card",
    ".chart-add-dialog",
    ".dashboard-hero",
    ".hero-body",
    ".hero-empty",
    ".sector-radar",
    ".watchlist-picks",
    ".eod-projection",
    ".alert-token",
)


def _static(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


class TestDashboardMarkupNoLongerHasTheBlocks:
    """index.html no longer contains the chart grid or the prediction hero."""

    def test_removed_ids_are_absent(self) -> None:
        html = _static("index.html")
        for node_id in REMOVED_IDS:
            assert f'id="{node_id}"' not in html

    def test_removed_headings_and_empty_copy_are_absent(self) -> None:
        html = _static("index.html")
        for text in REMOVED_TEXT:
            assert text not in html

    def test_the_rest_of_the_dashboard_is_kept(self) -> None:
        html = _static("index.html")
        assert 'id="bot-alerts-tile"' in html
        assert 'id="diagnostics-area"' in html
        assert 'id="market-signals-area"' in html
        assert 'id="news-feed"' in html


class TestDashboardJavaScriptNoLongerHasTheBlocks:
    """app.js no longer renders, polls or dialog-manages the removed blocks."""

    def test_removed_functions_and_events_are_absent(self) -> None:
        js = _static("app.js")
        for symbol in REMOVED_JS:
            assert symbol not in js

    def test_the_hero_endpoint_is_not_polled(self) -> None:
        assert "/api/dashboard/hero" not in _static("app.js")

    def test_no_innerHTML_sinks(self) -> None:
        assert "innerHTML" not in _static("app.js")


class TestDashboardCssNoLongerHasTheBlocks:
    """styles.css no longer carries the chart-grid, hero or token rules."""

    def test_removed_selectors_are_absent(self) -> None:
        css = _static("styles.css")
        for selector in REMOVED_CSS:
            assert selector not in css

    def test_navbar_status_pill_is_kept(self) -> None:
        assert ".navbar-status-pill" in _static("styles.css")


class TestBackendIsRetainedForReuse:
    """The endpoints and compute helpers stay for the new UI location."""

    def test_hero_endpoint_and_compute_helpers_are_kept(self) -> None:
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        assert '@router.get("/api/dashboard/hero")' in source
        assert "def _compute_sector_radar" in source
        assert "def _compute_watchlist_picks" in source
        assert "def _compute_eod_projections" in source

    def test_chart_endpoints_are_kept(self) -> None:
        source = (PACKAGE / "ui" / "routes" / "chart.py").read_text(encoding="utf-8")
        for route in (
            "/api/chart/symbols",
            "/api/chart/candles",
            "/api/chart/watchlist",
            "/api/chart/alerts",
        ):
            assert route in source

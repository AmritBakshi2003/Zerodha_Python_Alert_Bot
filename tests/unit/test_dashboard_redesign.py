"""Dashboard redesign: mission-control command center with hero section.

Section 10.1 of IMPLEMENTATION.md — the dashboard is redesigned from a vertical
scroll-heavy feed into a command center where all high-value intelligence sits
above the fold.

Layout:
- Left side: Today's Alerts (alert tokens, clickable → chart)
- Right side: Bot Alerts (bot status, buy/sell counts)
- User-defined chart grid with "+" button (popout dialog to add charts)
- Professional prediction columns (sector radar, watchlist picks, EOD projection)
- Interactive Q&A flow for prediction configuration
"""

from __future__ import annotations

import re
from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestDashboardLayout:
    """Static contract for the dashboard layout."""

    def test_bot_alerts_tile_exists(self) -> None:
        """The dashboard has a single full-width Bot Alerts tile."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="bot-alerts-tile"' in html
        assert 'class="bot-alerts-tile' in html

    def test_no_today_alerts_section(self) -> None:
        """Today's Alerts (labelled crypto tokens) is removed from the top area."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="today-alerts"' not in html
        assert 'id="alert-tokens"' not in html

    def test_bot_alerts_tile_has_status_refresh_button(self) -> None:
        """Refresh status button exists inside the tile."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="status-refresh"' in html

    def test_refresh_button_is_on_bot_alerts_title_line(self) -> None:
        """Refresh status is on the Bot Alerts title row (top-right)."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        header = html.split('class="bot-alerts-header"', 1)[1].split("</div>", 1)[0]
        assert 'id="bot-alerts-title"' in header
        assert 'id="status-refresh"' in header

    def test_status_dot_is_on_bot_not_running_line(self) -> None:
        """The status dot shares the status line with the bot status label."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        row = html.split('class="bot-status-row"', 1)[1].split("</div>", 1)[0]
        assert 'id="bot-status-dot"' in row
        assert 'id="bot-status-label"' in row

    def test_counts_are_on_status_line(self) -> None:
        """Buy/sell counts sit right-aligned on the bot status line."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        row = html.split('class="bot-status-row"', 1)[1].split("</div>", 1)[0]
        assert 'id="count-buys"' in row
        assert 'id="count-sells"' in row
        assert 'id="counts-date"' in row

    def test_alert_feed_reserves_space_for_five(self) -> None:
        """CSS reserves visible space for up to five compact alert boxes."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert re.search(r"\.bot-alerts-list\s*\{[^}]*min-height", css)
        assert ".bot-alert-row" in css

    def test_bot_alerts_tile_has_feed_and_counts(self) -> None:
        """The tile contains an alert feed and buy/sell counters."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="alert-feed"' in html
        assert 'id="count-buys"' in html
        assert 'id="count-sells"' in html
        assert 'id="counts-date"' in html

    def test_no_standalone_bot_not_running_box(self) -> None:
        """The old standalone 'Checking…' status card is folded into the tile."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="bot-status-card"' not in html
        assert 'class="status-grid"' not in html
        assert 'class="dashboard-top-row"' not in html


class TestNavbarStatusPill:
    """Static contract for the navbar status pill."""

    def test_navbar_status_pill_exists(self) -> None:
        """The topbar has a compact status pill badge."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "status-pill" in html or "navbar-status-pill" in html

    def test_status_pill_shows_bot_and_kite_state(self) -> None:
        """The status pill shows bot and Kite connection state."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "bot" in html.lower()
        assert "kite" in html.lower()


class TestChartGrid:
    """Static contract for the user-defined chart grid."""

    def test_chart_grid_exists(self) -> None:
        """The dashboard has a chart grid container."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="chart-grid"' in html

    def test_chart_add_button_exists(self) -> None:
        """The dashboard has a + button to add charts."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="chart-add-btn"' in html
        assert "+" in html.split('id="chart-add-btn"', 1)[1].split(">", 1)[1].split("<", 1)[0]

    def test_chart_grid_has_no_hardcoded_charts(self) -> None:
        """The chart grid starts empty (no hardcoded ATOM, UNI, LTC, BCH)."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        grid = html.split('id="chart-grid"', 1)[1].split("</div>", 1)[0]
        assert "ATOM" not in grid
        assert "UNI" not in grid
        assert "LTC" not in grid
        assert "BCH" not in grid


class TestDashboardHeroJavaScript:
    """JavaScript contract for the dashboard hero/alert tokens."""

    def test_refresh_dashboard_hero_exists(self) -> None:
        """app.js has a refreshDashboardHero function."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "async function refreshDashboardHero" in js

    def test_refresh_dashboard_hero_calls_api(self) -> None:
        """refreshDashboardHero calls /api/dashboard/hero."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        fn = js.split("async function refreshDashboardHero", 1)[1].split("\n}", 1)[0]
        assert "/api/dashboard/hero" in fn

    def test_refresh_dashboard_hero_in_timer(self) -> None:
        """The dashboard timer calls refreshDashboardHero."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        timer = js.split("function startDashboardTimer", 1)[1].split("\n}", 1)[0]
        assert "refreshDashboardHero" in timer

    def test_no_innerHTML_sinks_in_app_js(self) -> None:
        """app.js must not use innerHTML (alerts-only enforcement)."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "innerHTML" not in js


class TestDashboardHeroCSS:
    """CSS contract for the dashboard hero."""

    def test_dashboard_hero_css_exists(self) -> None:
        """styles.css has dashboard-hero styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".dashboard-hero" in css or "#dashboard-hero" in css

    def test_alert_token_css_exists(self) -> None:
        """styles.css has alert-token styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".alert-token" in css

    def test_navbar_status_pill_css_exists(self) -> None:
        """styles.css has navbar status pill styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert "status-pill" in css or "navbar-status-pill" in css

    def test_chart_grid_css_exists(self) -> None:
        """styles.css has chart-grid styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".chart-grid" in css or "#chart-grid" in css

    def test_chart_card_css_exists(self) -> None:
        """styles.css has chart-card styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".chart-card" in css

    def test_sector_radar_css_exists(self) -> None:
        """styles.css has sector-radar styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".sector-radar" in css

    def test_watchlist_picks_css_exists(self) -> None:
        """styles.css has watchlist-picks styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".watchlist-picks" in css

    def test_eod_projection_css_exists(self) -> None:
        """styles.css has eod-projection styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".eod-projection" in css

"""Dashboard shell: the Bot Alerts tile, the navbar pill and the alert feed.

Section 10.1 of IMPLEMENTATION.md — the dashboard was folded into a single
mission-control page. The chart grid and the prediction hero moved out of the
dashboard (their markup, JS and CSS are gone; the backend stays for reuse), so
this file only pins what the page still ships:

- Bot Alerts tile (bot status, buy/sell counts, delivered alerts)
- navbar status pill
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


class TestDashboardJavaScript:
    """JavaScript contract for the dashboard shell."""

    def test_no_innerHTML_sinks_in_app_js(self) -> None:
        """app.js must not use innerHTML (alerts-only enforcement)."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "innerHTML" not in js


class TestNavbarStatusPillCSS:
    """CSS contract for the navbar status pill."""

    def test_navbar_status_pill_css_exists(self) -> None:
        """styles.css has navbar status pill styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert "status-pill" in css or "navbar-status-pill" in css

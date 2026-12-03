"""Dashboard redesign: mission-control command center with hero section.

Section 10.1 of IMPLEMENTATION.md — the dashboard is redesigned from a vertical
scroll-heavy feed into a command center where all high-value intelligence sits
above the fold.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestDashboardHeroStaticMarkup:
    """Static contract for the hero section added in §10.1.2."""

    def test_dashboard_hero_section_exists(self) -> None:
        """The dashboard page has a hero section above the fold."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="dashboard-hero"' in html
        assert 'id="dashboard-hero-title"' in html

    def test_hero_section_is_between_status_and_market_signals(self) -> None:
        """The hero section appears between the bot-alerts area and market-signals area."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        bot_end = html.index('id="bot-alerts-area"')
        hero_pos = html.index('id="dashboard-hero"')
        market_start = html.index('id="market-signals-area"')
        assert bot_end < hero_pos < market_start

    def test_hero_section_has_alert_tokens(self) -> None:
        """The hero section contains clickable alert tokens."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        hero = html.split('id="dashboard-hero"', 1)[1].split('id="market-signals-area"', 1)[0]
        assert "alert-token" in hero

    def test_hero_section_has_3_columns(self) -> None:
        """The hero body has 3 columns: sector radar, watchlist picks, EOD projection."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        hero = html.split('id="dashboard-hero"', 1)[1].split('id="market-signals-area"', 1)[0]
        assert "sector-radar" in hero
        assert "watchlist-picks" in hero
        assert "eod-projection" in hero

    def test_hero_alert_tokens_are_clickable(self) -> None:
        """Alert tokens in the hero section link to the chart page."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        fn = js.split("function renderDashboardHero", 1)[1].split("\n}", 1)[0]
        assert 'href = "#/chart?symbol="' in fn
        assert "alert-token" in fn


class TestDashboardNavbarStatusPillStaticMarkup:
    """Static contract for the navbar status pill added in §10.1.1."""

    def test_navbar_status_pill_exists(self) -> None:
        """The topbar has a compact status pill badge."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "status-pill" in html or "navbar-status-pill" in html

    def test_status_pill_shows_bot_and_kite_state(self) -> None:
        """The status pill shows bot and Kite connection state."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "bot" in html.lower()
        assert "kite" in html.lower()


class TestDashboardHeroJavaScript:
    """JavaScript contract for the hero section."""

    def test_refresh_dashboard_hero_exists(self) -> None:
        """app.js has a refreshDashboardHero function."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "async function refreshDashboardHero" in js

    def test_refresh_dashboard_hero_calls_api(self) -> None:
        """refreshDashboardHero calls /api/dashboard/hero."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        fn = js.split("async function refreshDashboardHero", 1)[1].split("\n}", 1)[0]
        assert "/api/dashboard/hero" in fn

    def test_refresh_dashboard_hero_in_dashboard_timer(self) -> None:
        """The dashboard timer calls refreshDashboardHero."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        timer = js.split("function startDashboardTimer", 1)[1].split("\n}", 1)[0]
        assert "refreshDashboardHero" in timer

    def test_render_dashboard_hero_populates_tokens(self) -> None:
        """renderDashboardHero populates alert token elements."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "function renderDashboardHero" in js
        render = js.split("function renderDashboardHero", 1)[1].split("\n}", 1)[0]
        assert "alert-token" in render

    def test_no_innerHTML_sinks_in_app_js(self) -> None:
        """app.js must not use innerHTML (alerts-only enforcement)."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "innerHTML" not in js


class TestDashboardHeroCSS:
    """CSS contract for the hero section."""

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

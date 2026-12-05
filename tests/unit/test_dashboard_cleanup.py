"""Dashboard cleanup: chart-grid persistence, hero empty states, dead code.

These pin three fixes on the dashboard page:

* the prediction-hero poll must not wipe the user's chart cards;
* the three hero columns and the chart grid must show honest empty copy;
* the dead ``escapeHtml`` helper and the removed Today's Alerts CSS are gone.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def _function(js: str, header: str) -> str:
    return js.split(header, 1)[1].split("\nfunction ", 1)[0]


class TestChartGridSurvivesHeroRefresh:
    """The 5 s hero poll must not touch the chart grid."""

    def test_render_dashboard_hero_does_not_clear_the_chart_grid(self) -> None:
        fn = _function(_read("app.js"), "function renderDashboardHero")
        assert "chart-grid" not in fn
        assert "chartGrid" not in fn

    def test_chart_add_listener_is_the_writer(self) -> None:
        js = _read("app.js")
        listener = js.split('document.addEventListener("chart-add"', 1)[1].split("});", 1)[0]
        assert "chart-grid" in listener
        assert "appendChild" in listener


class TestHeroEmptyStates:
    """Empty hero columns and an empty chart grid say so, instead of showing nothing."""

    def test_empty_state_nodes_exist(self) -> None:
        html = _read("index.html")
        for node_id in (
            "sector-empty",
            "picks-empty",
            "projection-empty",
            "chart-grid-empty",
        ):
            assert f'id="{node_id}"' in html

    def test_render_dashboard_hero_toggles_column_empty_states(self) -> None:
        fn = _function(_read("app.js"), "function renderDashboardHero")
        for node_id in ("sector-empty", "picks-empty", "projection-empty"):
            assert node_id in fn

    def test_chart_grid_empty_state_tracks_cards(self) -> None:
        js = _read("app.js")
        assert "function syncChartGridEmpty" in js
        assert "chart-grid-empty" in js

    def test_hero_empty_css_exists(self) -> None:
        assert ".hero-empty" in _read("styles.css")


class TestDeadDashboardCodeRemoved:
    """Dead helpers and the removed Today's Alerts CSS are cleaned up."""

    def test_escape_html_helper_removed(self) -> None:
        assert "function escapeHtml" not in _read("app.js")

    def test_today_alerts_css_removed(self) -> None:
        assert ".today-alerts" not in _read("styles.css")

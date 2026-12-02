"""Chart opt-in and watchlist buttons must follow the user, not page loads."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "src/kite_alerts/ui/static/chart.js"


def _body(marker: str) -> str:
    js = CHART.read_text(encoding="utf-8")
    return js.split(marker, 1)[1].split("\n}", 1)[0]


def test_chart_does_not_auto_enable_alerts_on_load_or_revisit() -> None:
    """Only an explicit button click may opt a pair into the alert lane.

    initChart() and onShowChart() used to call ensureSourceAlerts(), which
    POSTed enabled:true on every page load and tab revisit. A pair the user
    had disabled came back enabled after a reload.
    """
    assert "ensureSourceAlerts()" not in _body("async function initChart()")
    assert "ensureSourceAlerts()" not in _body("export async function onShowChart()")


def test_enable_still_runs_from_the_click_handler() -> None:
    """Removing the load-time call must not remove the button's one-click path."""
    click = _body("async function toggleChartAlerts()")
    assert "await ensureSourceAlerts();" in click


def test_source_and_symbol_changes_do_not_opt_in() -> None:
    """Selecting a chart is not consent; the button is."""
    assert "ensureSourceAlerts()" not in _body('byId("chart-source").addEventListener("change"')
    assert "ensureSourceAlerts()" not in _body('byId("chart-symbol").addEventListener("change"')


def test_watchlist_actions_do_not_touch_alert_pairs() -> None:
    """Watchlist buttons manage only the watchlist, never alert opt-in."""
    for marker in (
        "async function toggleChartWatchlist()",
        "async function addWatchlist()",
        "async function removeWatchlist(symbol)",
    ):
        body = _body(marker)
        assert "loadAlertPairs()" not in body
        assert "refreshAlerts()" not in body
    routes = (ROOT / "src/kite_alerts/ui/routes/chart.py").read_text(encoding="utf-8")
    assert "enable_alert_pair" not in routes
    assert "disable_alert_pair" not in routes

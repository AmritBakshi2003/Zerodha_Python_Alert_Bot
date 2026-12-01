"""Chart page: two distinct alert areas, the second follows source + symbol."""

from __future__ import annotations

from pathlib import Path

CHART = Path("src/kite_alerts/ui/static/chart.js")
HTML = Path("src/kite_alerts/ui/static/index.html")


def test_two_alert_areas_exist() -> None:
    html = HTML.read_text(encoding="utf-8")
    assert 'id="alert-feed"' in html  # Dashboard/bot alerts area
    assert 'id="chart-alert-feed"' in html  # chart source/symbol area
    assert 'id="chart-alert-summary"' in html  # short collapsed line
    assert 'id="chart-alert-detail"' in html  # full line when expanded
    assert 'id="chart-alert-latest"' in html  # small latest Buy/Sell indicator
    # The indicator must live inside <summary>, so "Buy @ 60560.72  12:25" stays
    # visible when the "Latest alerts" panel is collapsed.
    summary = html.split("<summary>", 1)[1].split("</summary>", 1)[0]
    assert 'id="chart-alert-latest"' in summary


def test_chart_alerts_use_the_labelled_endpoint_and_clock() -> None:
    js = CHART.read_text(encoding="utf-8")
    function = js.split("async function refreshAlerts()", 1)[1].split("/* ---", 1)[0]
    assert '"/api/chart/alerts?"' in function
    assert '"/api/chart/clock"' in function
    assert "state.market" in function
    assert "formatLatestAlertLine" in function
    assert "formatShortSummary" in function
    assert "chart-alert-detail" in function
    assert "chart-alert-latest" in function
    assert "formatLatestAlertIndicator" in function
    assert "countToday" in function
    assert "No alerts yet for this chart." in function
    assert "none yet" not in function
    # O7/M12 follow-up: the "today" day key must be a real IST date, never the
    # time-only market clock string (which made the BUY/SELL counts always 0).
    assert "countToday(rows, istDay())" in function


def test_source_and_symbol_changes_refresh_the_summary() -> None:
    js = CHART.read_text(encoding="utf-8")
    source_handler = js.split('byId("chart-source").addEventListener', 1)[1].split("});", 1)[0]
    symbol_handler = js.split('byId("chart-symbol").addEventListener', 1)[1].split("});", 1)[0]
    assert "refreshAlerts" in source_handler
    assert "refreshAlerts" in symbol_handler

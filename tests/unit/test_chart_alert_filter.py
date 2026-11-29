"""Chart alert strip must follow the selected source AND symbol."""

from __future__ import annotations

from pathlib import Path

CHART = Path("src/kite_alerts/ui/static/chart.js")


def test_refresh_alerts_reads_the_labelled_source_specific_endpoint() -> None:
    js = CHART.read_text(encoding="utf-8")
    function = js.split("async function refreshAlerts()", 1)[1].split("/* ---", 1)[0]
    assert '"/api/chart/alerts?"' in function
    assert "alertsForSelection" in function
    assert '"/api/alerts/recent' in function  # only for kite_live bot alerts


def test_source_and_symbol_changes_refresh_the_alert_strip() -> None:
    js = CHART.read_text(encoding="utf-8")
    source_handler = js.split('byId("chart-source").addEventListener', 1)[1].split("});", 1)[0]
    symbol_handler = js.split('byId("chart-symbol").addEventListener', 1)[1].split("});", 1)[0]
    assert "refreshAlerts" in source_handler
    assert "refreshAlerts" in symbol_handler


def test_alert_count_and_summary_use_the_filtered_rows() -> None:
    js = CHART.read_text(encoding="utf-8")
    function = js.split("async function refreshAlerts()", 1)[1].split("/* ---", 1)[0]
    assert "chart-alert-count" in function
    assert "chart-alert-summary" in function

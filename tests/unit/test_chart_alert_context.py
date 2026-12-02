"""Chart page: two distinct alert areas, the second follows source + symbol."""

from __future__ import annotations

from pathlib import Path

CHART = Path("src/kite_alerts/ui/static/chart.js")
HTML = Path("src/kite_alerts/ui/static/index.html")
ROUTES_ALERTS = Path("src/kite_alerts/ui/routes/alerts.py")


def test_two_alert_areas_exist() -> None:
    html = HTML.read_text(encoding="utf-8")
    assert 'id="alert-feed"' in html  # Dashboard/bot alerts area
    assert (
        'id="chart-alert-feed"' not in html
    )  # chart feed removed; only summary/detail/indicator remain
    assert 'id="chart-alert-summary"' in html  # short collapsed line
    assert 'id="chart-alert-detail"' in html  # full line when expanded
    assert 'id="chart-alert-latest"' in html  # small latest Buy/Sell indicator
    # The indicator must live inside <summary>, so "Buy @ 60560.72  12:25" stays
    # visible when the "Latest alerts" panel is collapsed.
    summary = html.split("<summary>", 1)[1].split("</summary>", 1)[0]
    assert 'id="chart-alert-latest"' in summary


def test_latest_alert_indicator_uses_theme_aware_presentation() -> None:
    html = HTML.read_text(encoding="utf-8")
    css = Path("src/kite_alerts/ui/static/styles.css").read_text(encoding="utf-8")
    js = CHART.read_text(encoding="utf-8")
    refresh = js.split("async function refreshAlerts()", 1)[1].split("/* ---", 1)[0]

    assert 'class="chart-alert-latest"' in html
    assert 'id="chart-alert-latest" data-side=""' in html
    assert 'class="muted small chart-alert-line" id="chart-alert-detail"' in html
    assert 'style="margin-left:auto;"' not in html
    assert ".chart-alert-panel summary .chart-alert-latest" in css
    assert '.chart-alert-latest[data-side="BUY"] { color: var(--buy); }' in css
    assert '.chart-alert-latest[data-side="SELL"] { color: var(--sell); }' in css
    assert "latestEl.dataset.side" in refresh
    assert "latestEl.style.color" not in refresh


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
    assert "istDay()" in function
    # The "today" day key must be a real IST date, never the time-only market clock.
    assert "countToday(rows, istDay())" in function


def test_source_and_symbol_changes_refresh_the_summary() -> None:
    js = CHART.read_text(encoding="utf-8")
    source_handler = js.split('byId("chart-source").addEventListener', 1)[1].split("});", 1)[0]
    symbol_handler = js.split('byId("chart-symbol").addEventListener', 1)[1].split("});", 1)[0]
    assert "refreshAlerts" in source_handler
    assert "refreshAlerts" in symbol_handler


# --- M13: alert surface consistency regressions ---


def test_ui_alerts_today_limits_after_source_symbol_filter() -> None:
    """
    Defect A: /api/ui-alerts/today applies LIMIT 200 *before* filtering by
    source/symbol, silently dropping the oldest alerts for the requested
    combination on busy days. The fix must push source/symbol into the DB query
    so the cap applies *after* filtering.
    """
    py = ROUTES_ALERTS.read_text(encoding="utf-8")
    today_func = py.split("def today_context(", 1)[1].split("def ", 1)[0]
    # source and symbol should be passed to store.recent() so the DB query
    # filters before the LIMIT.
    assert "source=source" in today_func
    assert "symbol=symbol" in today_func


def test_ui_alerts_generic_limits_after_source_filter() -> None:
    """
    Defect A (continued): /api/ui-alerts applies LIMIT 100 before filtering by source.
    """
    py = ROUTES_ALERTS.read_text(encoding="utf-8")
    ui_alerts_func = py.split("def ui_alerts(", 1)[1].split("def ", 1)[0]
    # source should be passed to store.recent()
    assert "source=source" in ui_alerts_func


def test_chart_bot_strip_uses_bot_own_counts() -> None:
    """
    The bot strip (chart-count-buys/sells) must show the bot's own journal counts
    from /api/status.today (kite_live), not the chart's selected source+symbol counts.
    """
    js = CHART.read_text(encoding="utf-8")
    refresh_status = js.split("async function refreshStatus()", 1)[1].split("async function ", 1)[0]
    # It SHOULD use today.buys/sells (the bot's journal) for the strip.
    assert "today.buys" in refresh_status
    assert "today.sells" in refresh_status
    # It should NOT use the chart's selected source counts from state.alertCounts.
    assert "state.alertCounts" not in refresh_status


def test_alert_pairs_are_parsed_without_splitting_symbol_colons() -> None:
    """A symbol such as ``NSE:BANK NIFTY`` must survive the pair round-trip.

    ``/api/alerts/sources`` returns ``["source:symbol", ...]``. Splitting those
    labels on every colon produced the symbol ``NSE`` instead of
    ``NSE:BANK NIFTY``, so the toggle never matched and needed several clicks.
    The parsing now lives in a tested module and the chart imports it.
    """
    js = CHART.read_text(encoding="utf-8")
    assert 'from "./chart_alert_pairs.js"' in js
    assert "parseAlertPairs(data.pairs)" in js
    # The old, broken shapes must not come back.
    assert 'split(":")' not in js
    assert "parts[1]" not in js


def test_chart_alert_button_has_no_side_note() -> None:
    """The "Display alerts for this chart" button must not carry a note.

    The inline "Display-only alerts enabled for … this session." text sat
    beside the button and has been removed; the status badge is the only
    place that reports the enabled pair now.
    """
    html = HTML.read_text(encoding="utf-8")
    js = CHART.read_text(encoding="utf-8")
    assert 'id="chart-alert-enable"' in html
    assert 'id="chart-alert-enable-note"' not in html
    assert "Display-only alerts enabled for" not in js
    assert "Display-only alerts disabled for" not in js
    assert "Click to enable display-only alerts for" not in js


def test_chart_has_a_watchlist_toggle_beside_the_alert_toggle() -> None:
    """The "Latest alerts" actions carry a second, watchlist toggle button.

    Adding the currently charted pair to the watchlist from here saves the
    owner a trip to the Watchlist panel and keeps the watchlist user-curated.
    """
    html = HTML.read_text(encoding="utf-8")
    js = CHART.read_text(encoding="utf-8")
    actions = html.split('class="chart-alert-actions"', 1)[1].split("</div>", 1)[0]
    assert 'id="chart-alert-enable"' in actions
    assert 'id="chart-watchlist-toggle"' in actions
    assert "Add to Watchlist" in actions
    assert "toggleChartWatchlist" in js
    assert "Remove from Watchlist" in js
    assert '"/api/chart/watchlist"' in js
    assert "watchlistSymbols" in js


def test_load_alert_pairs_keeps_the_button_in_sync() -> None:
    """The button must follow the server's pair list after every reload.

    Without this, a disable that the server still reports as enabled left the
    button showing "Enable" until a full page refresh.
    """
    js = CHART.read_text(encoding="utf-8")
    body = js.split("async function loadAlertPairs()", 1)[1].split("\n}", 1)[0]
    assert "updateCurrentPairEnabled()" in body
    assert "updateAlertButton()" in body

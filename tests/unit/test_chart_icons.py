"""Static contract for the alert/watchlist icons in the chart panel."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src/kite_alerts/ui/static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_status_line_removed_from_html() -> None:
    html = _read("index.html")
    assert 'id="chart-alert-status"' not in html
    # The icons live in the actions row
    actions = html.split('class="chart-alert-actions"', 1)[1].split("</div>", 1)[0]
    assert 'id="chart-alert-icon"' in actions
    assert 'id="chart-watchlist-icon"' in actions
    assert 'role="img"' in actions
    assert "aria-label" in actions


def test_updateAlertStatusBadge_removed_from_chart_js() -> None:
    js = _read("chart.js")
    assert "updateAlertStatusBadge" not in js
    assert "chart-alert-status" not in js
    # The alert button update must set data-on on the bell
    alert_body = js.split("function updateAlertButton()", 1)[1].split("\n}", 1)[0]
    assert "chart-alert-icon" in alert_body
    assert "dataset.on" in alert_body
    # The watchlist button update must set data-on on the eye
    watch_body = js.split("function updateWatchlistButton()", 1)[1].split("\n}", 1)[0]
    assert "chart-watchlist-icon" in watch_body
    assert "dataset.on" in watch_body


def test_icons_show_muted_when_off_via_css() -> None:
    css = _read("styles.css")
    assert '.chart-icon[data-on="false"]' in css
    # Icons are shown but muted (gray) when off, not hidden
    assert "display: inline-block" in css
    assert "#6B7280" in css  # muted neutral gray
    assert '.chart-icon[data-on="true"]' in css
    assert "#FBBF24" in css  # amber-yellow for active


def test_icons_svg_inline_no_external_asset() -> None:
    html = _read("index.html")
    assert "<svg" in html
    assert 'id="chart-alert-icon"' in html
    assert 'id="chart-watchlist-icon"' in html

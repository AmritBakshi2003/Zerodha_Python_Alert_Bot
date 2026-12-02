"""Plain-language copy rules for trader-facing text.

These are static contract tests: the web app is HTML/JS served by Python, so
the exact strings that reach a trader are pinned here. Every assertion below
fails on the pre-fix copy (singular/plural bugs, wrong ordering, stale
placeholders and a wrong setup instruction) and passes after the copy edit.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src/kite_alerts/ui/static"
UI = ROOT / "src/kite_alerts/ui"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_chart_alerts_use_singular_for_one() -> None:
    js = _read(STATIC / "chart_alert_summary.js")
    assert 'alerts === 1 ? "alert" : "alerts"' in js
    assert 'buys === 1 ? "buy" : "buys"' in js
    assert 'sells === 1 ? "sell" : "sells"' in js
    assert '+ " alerts today"' not in js
    assert '+ " buys / "' not in js


def test_e2e_expectations_use_singular() -> None:
    e2e = _read(ROOT / "tests/e2e_ui/test_chart_alert_context_e2e.py")
    js_test = _read(ROOT / "tests/js/chart_alert_summary.test.mjs")
    assert "1 alerts today" not in e2e
    assert "1 buys / 0 sells" not in e2e
    assert "1 alert today" in e2e
    assert "1 buy / 0 sells" in e2e
    assert "54 alerts today" in js_test
    assert "1 buy / 2 sells" in js_test


def test_practice_and_api_count_buys_before_sells() -> None:
    js = _read(STATIC / "practice.js")
    shared = _read(UI / "routes/shared.py")
    assert "alert(s)" not in js
    assert "alert(s)" not in shared
    assert 'counts.buys + " BUY, "' in js
    assert 'counts.sells + " SELL. "' in js
    assert js.index('counts.buys + " BUY, "') < js.index('counts.sells + " SELL. "')
    assert "{timeline.buys} BUY and {timeline.sells} SELL" in shared


def test_setup_messages_are_correct_for_dashboard_test_alerts() -> None:
    text = _read(UI / "test_alert.py")
    assert "then restart the bot" not in text
    assert "channel(s)" not in text
    assert "notification channels in Settings" in text


def test_fake_copy_is_removed() -> None:
    html = _read(STATIC / "index.html")
    app = _read(STATIC / "app.js")
    settings = _read(STATIC / "settings.js")
    store = _read(UI / "settings_store.py")
    assert "No alerts yet. Try the Practice page." not in html
    assert "headline(s)" not in app
    assert "alert(s)" not in app
    assert "second(s)" not in settings
    assert "second(s)" not in store


def test_attribution_does_not_use_cyrillic_c() -> None:
    html = _read(STATIC / "index.html")
    shared = _read(UI / "routes/shared.py")
    assert "\u0441" not in html  # Cyrillic small letter es
    assert "\u0441" not in shared
    assert "(c) 2025 TradingView" in html


def test_signal_meter_counts_only_available_rules() -> None:
    service = _read(UI / "chart/service.py")
    assert "of 5 agree" not in service
    assert "available = sum(" in service

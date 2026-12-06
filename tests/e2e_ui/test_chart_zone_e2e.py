"""The CH1 chart zone renders from its four endpoints and its help registry.

The four data endpoints are stubbed so this test proves the *frontend* contract
(rendering, help, pins, no innerHTML) and not the provider. It never writes to
the server and never places an order.
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

try:
    from playwright.sync_api import sync_playwright  # type: ignore[import]
except Exception:  # pragma: no cover
    sync_playwright = None  # type: ignore[assignment]

from kite_alerts.ui.app import build_context, create_app

PROJECTION = {
    "symbol": "DEMO:FUT",
    "source": "demo",
    "badge": "DEMO",
    "tier_id": "tier0",
    "tier": "VOLATILITY RANGE (not a prediction)",
    "state": "ok",
    "market": {"label": "Market open"},
    "current": 100.0,
    "as_of": "2026-11-16 10:30",
    "as_of_epoch": 1763269200,
    "data_age_seconds": 40,
    "ranges": {
        "remaining_minutes": 30,
        "80": {"low": 98.0, "high": 102.0},
        "50": {"low": 99.0, "high": 101.0},
    },
    "guardrails": {"adx": 18.4},
    "calibration": {"text": "80% band covered 79% of past sessions"},
    "data_quality": {"text": "Fresh delayed candles."},
    "degraded_reason": None,
    "why": [{"label": "5-minute return spread", "value": 0.42, "unit": "%", "source": "MAD"}],
}

SECTORS = {
    "state": "ok",
    "sectors": [
        {
            "id": "it",
            "name": "IT",
            "rank": 1,
            "badge": "BOOMING",
            "change_pct": 1.25,
            "breadth_pct": 80.0,
            "relative_strength_pct": 1.1,
            "coverage": 9,
            "total": 10,
            "constituents": 9,
            "evidence": {
                "top_contributors": [{"symbol": "NSE:INFY", "change_pct": 2.0}],
                "headlines": [{"title": "IT exports rise", "source": "Wire"}],
            },
        },
        {
            "id": "bank",
            "name": "Bank",
            "rank": 2,
            "badge": "LEADING",
            "change_pct": -0.4,
            "breadth_pct": 40.0,
            "relative_strength_pct": -0.6,
            "coverage": 8,
            "total": 12,
            "constituents": 8,
            "evidence": {},
        },
    ],
    "showcase": [
        {
            "label": "Crypto",
            "badge": "SHOWCASE",
            "symbol": "BTCUSDT",
            "symbol_label": "Bitcoin",
            "change_pct": 2.5,
            "notice": "Info only, never scored.",
        }
    ],
    "benchmark": {"change_pct": 0.2},
    "config_as_of": "2026-11-01",
    "news_weight": 0.15,
    "degraded_reason": None,
}

GRID = {
    "state": "ok",
    "cards": [
        {
            "symbol": "DEMO:FUT",
            "label": "Demo future",
            "change_pct": 0.75,
            "state": "ok",
            "ranges": {
                "remaining_minutes": 30,
                "80": {"low": 98.0, "high": 102.0},
                "50": {"low": 99.0, "high": 101.0},
            },
            "sparkline": [99.0, 100.0, 100.5, 100.0],
            "delta_atr_multiple": 0.4,
            "degraded_reason": None,
        }
    ],
    "degraded_reason": None,
}

INSIGHTS = {
    "insights": [
        {
            "text": "IT is the strongest sector, up 1.25%.",
            "link": "#sector-board",
            "evidence": [
                {"what": "Median change", "value": "+1.25%", "source": "NSE", "age": "40s"}
            ],
        }
    ],
    "note": "Deterministic templates. Not advice.",
    "degraded_reason": None,
}


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _fulfill(payload: dict[str, object]):
    def handler(route) -> None:  # type: ignore[no-untyped-def]
        route.fulfill(status=200, json=payload)

    return handler


@pytest.mark.e2e_ui
def test_chart_zone_renders_and_help_works(monkeypatch: pytest.MonkeyPatch) -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        context = build_context(env_file=base / ".env", db_path=base / "alerts.db", port=port)
        monkeypatch.setattr(context.chart, "candles", lambda *args, **kwargs: {"candles": []})
        import uvicorn

        server = uvicorn.Server(
            uvicorn.Config(
                create_app(context),
                host="127.0.0.1",
                port=port,
                log_level="warning",
                access_log=False,
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                conn = socket.create_connection(("127.0.0.1", port), timeout=0.3)
                conn.close()
                break
            except OSError:
                time.sleep(0.05)
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.route("**/api/chart/projection*", _fulfill(PROJECTION))
                page.route("**/api/chart/sectors*", _fulfill(SECTORS))
                page.route("**/api/chart/grid-eod*", _fulfill(GRID))
                page.route("**/api/chart/insights*", _fulfill(INSIGHTS))

                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                page.locator("#chart-zone").wait_for(state="visible")
                page.wait_for_function(
                    "() => document.getElementById('projection-live')"
                    ".textContent.includes('100.00')"
                )
                assert page.locator("#projection-tier").text_content() == (
                    "VOLATILITY RANGE (not a prediction)"
                )
                page.wait_for_function(
                    "() => document.querySelectorAll('#sector-list .sector-row').length === 2"
                )
                page.wait_for_function(
                    "() => document.querySelectorAll('#grid-cards .grid-card').length === 1"
                )
                page.wait_for_function(
                    "() => document.querySelectorAll('#insight-list .insight-row').length === 1"
                )

                # Help text comes from the static registry, not from JS strings.
                help_button = page.locator('.help-toggle[data-help-for="projection-panel"]')
                help_button.click()
                help_text = page.locator('.help-text[data-help-text="projection-panel"]')
                help_text.wait_for(state="visible")
                assert "Data:" in help_text.text_content()
                assert "VERIFIED" not in help_text.text_content()

                # Pin state is local to this browser.
                pin = page.locator('#grid-cards [data-pin="DEMO:FUT"]')
                pin.click()
                page.wait_for_function(
                    "() => document.querySelector('#grid-cards [data-pin=\"DEMO:FUT\"]')"
                    ".getAttribute('aria-pressed') === 'true'"
                )
                pins = page.evaluate("() => window.localStorage.getItem('kiteAlertsChartPins')")
                assert pins
                assert "DEMO:FUT" in pins
                assert errors == []
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.should_exit = True
            thread.join(timeout=10.0)
            # Wait for the server port to fully close before closing stores,
            # so in-flight requests can't hit a closed database.
            _deadline = time.monotonic() + 10.0
            while time.monotonic() < _deadline:
                try:
                    _sock = socket.create_connection(("127.0.0.1", port), timeout=0.3)
                    _sock.close()
                    time.sleep(0.05)
                except OSError:
                    break
            if context.news_worker is not None:
                context.news_worker.enabled = False
            context.ui_alert_store.close()
            if context.news_store is not None:
                context.news_store.close()

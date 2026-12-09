"""The chart's contextual alert line follows source + symbol."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import pandas as pd
import pytest

try:
    from playwright.sync_api import sync_playwright  # type: ignore[import]
except Exception:  # pragma: no cover
    sync_playwright = None  # type: ignore[assignment]

from kite_alerts.core.clock import IST
from kite_alerts.core.models import Side
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_alerts import SourceAlert


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.mark.e2e_ui
def test_summary_follows_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        context = build_context(env_file=base / ".env", db_path=base / "alerts.db", port=port)
        # Enabling the selected pair must not fetch real candles or record extra
        # alerts: this test asserts against only the two rows seeded below.
        monkeypatch.setattr(context.chart, "candles", lambda *args, **kwargs: {"candles": []})
        assert context.ui_alert_store is not None
        now = pd.Timestamp.now(tz=IST).replace(second=0, microsecond=0)
        for source, symbol in (("nse_delayed", "NSE:TITAN"), ("crypto_showcase", "LTC")):
            context.ui_alert_store.record(
                SourceAlert(
                    source_id=source,
                    symbol=symbol,
                    side=Side.BUY,
                    ts=now,
                    price=100,
                    reasons=(f"{source} reason",),
                    rules_used=(),
                    rules_available=3,
                )
            )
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
                # Stub network-heavy chart endpoints to make the test hermetic/deterministic.
                # These perform real yfinance calls (sectors, watchlist, grid, etc.) which can
                # saturate Chromium's 6-connection limit and starve /api/chart/alerts.
                # All callers wrap api() in try/catch, so minimal payloads are safe.
                page.route(
                    "**/api/chart/clock*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "market": {
                                "label": "Closed — weekend",
                                "state": "closed",
                                "now_ist": str(now),
                            },
                        },
                    ),
                )
                page.route(
                    "**/api/chart/watchlist*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "items": [],
                            "checked_at": "00:00",
                        },
                    ),
                )
                page.route(
                    "**/api/chart/sectors*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "state": "ok",
                            "sectors": [],
                            "showcase": [],
                            "config_as_of": "test",
                            "news_weight": 0,
                            "benchmark": {"label": "NIFTY 50", "change_pct": None},
                            "degraded_reason": "",
                        },
                    ),
                )
                page.route(
                    "**/api/chart/grid-eod*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "cards": [],
                        },
                    ),
                )
                page.route(
                    "**/api/chart/insights*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "insights": [],
                        },
                    ),
                )
                page.route(
                    "**/api/chart/projection*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "state": "unsupported",
                            "badge": "DELAYED",
                            "current": 0,
                            "data_age_seconds": 0,
                        },
                    ),
                )
                page.route(
                    "**/api/chart/live*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "candles": [],
                            "freshness": {},
                            "signal": {},
                            "message": "",
                            "stale": False,
                            "market": {},
                        },
                    ),
                )
                page.route(
                    "**/api/chart/zone/sector-boom*",
                    lambda r: r.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "state": "ok",
                            "sectors": [],
                        },
                    ),
                )
                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                page.locator("#chart-source").wait_for(state="visible")

                # Wait for the chart JS to finish loading and populate symbol options.
                page.wait_for_function(
                    "() => document.querySelectorAll('#chart-symbol option').length > 1"
                )

                def summary(source: str, symbol: str) -> str:
                    page.locator("#chart-source").select_option(source)
                    # Wait for the new source's symbols to load into the selector.
                    page.wait_for_function(
                        "() => document.querySelectorAll('#chart-symbol option').length > 1"
                    )
                    # Wait for the alert API response triggered by the symbol change.
                    # Use a predicate that matches the selected symbol in the query string
                    # (URL-encoded) to avoid catching a stale response from the source change.
                    encoded_symbol = urllib.parse.quote(symbol, safe="")
                    with page.expect_response(
                        lambda r: (
                            "/api/chart/alerts" in r.url and f"symbol={encoded_symbol}" in r.url
                        )
                    ):
                        page.locator("#chart-symbol").select_option(symbol)
                    # Wait for the summary to render after the response.
                    # Use a source+symbol-specific string so we don't return early
                    # on a stale summary from a previous symbol (e.g. "Crypto showcase (BTC)"
                    # when we asked for LTC). The source change handler's refreshAlerts()
                    # can write a summary for the first symbol of the new source before
                    # select_option(symbol) triggers the symbol-specific refresh.
                    if source == "crypto_showcase":
                        expected_fragment = "Crypto showcase (LTC)"
                    else:
                        expected_fragment = "Delayed NSE (NSE:TITAN)"
                    page.wait_for_function(
                        "() => (document.getElementById('chart-alert-summary')?.textContent || '')"
                        f".includes('{expected_fragment}')"
                    )
                    return (page.locator("#chart-alert-summary").text_content() or "").strip()

                nse = summary("nse_delayed", "NSE:TITAN")
                detail = page.locator("#chart-alert-detail").text_content() or ""
                assert "1 alert today" in nse
                assert "Delayed NSE (NSE:TITAN)" in nse
                assert "Closed — weekend" in nse
                assert "1 buy / 0 sells" in detail
                assert "BUY @ ₹100.00" in detail
                assert "Delayed NSE (NSE:TITAN)" in detail
                assert "Closed — weekend" in detail

                crypto = summary("crypto_showcase", "LTC")
                detail = page.locator("#chart-alert-detail").text_content() or ""
                assert "1 alert today" in crypto
                assert "Crypto showcase (LTC)" in crypto
                assert "Market open 24/7" in crypto
                assert "1 buy / 0 sells" in detail
                assert "BUY @ ₹100.00" in detail
                assert "Crypto showcase (LTC)" in detail
                assert "Market open 24/7" in detail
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


@pytest.mark.e2e_ui
def test_toggle_state_survives_a_browser_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    """A single click opts in; a later disable must still be disabled after reload."""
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
                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                page.locator("details.chart-alert-panel summary").click()
                button = page.locator("#chart-alert-enable")
                button.wait_for(state="visible")
                page.locator("#chart-source").select_option("nse_delayed")
                page.locator("#chart-symbol").select_option("NSE:TITAN")

                # One click is enough to opt in; the label flips immediately.
                def wait_for_chart_init() -> None:
                    # The static HTML already says "Enable…"; wait until JS has
                    # loaded the server's pair list and watchlist before asserting.
                    page.wait_for_function(
                        "() => document.querySelectorAll('#chart-symbol option').length > 1"
                    )
                    page.wait_for_function(
                        "() => (document.getElementById('watchlist-status')?.textContent || '')"
                        ".startsWith('Updated')"
                    )
                    page.wait_for_timeout(400)

                wait_for_chart_init()
                # Wait for the POST to /api/alerts/sources to complete
                with page.expect_response(
                    lambda r: r.url.endswith("/api/alerts/sources") and r.request.method == "POST"
                ) as response_info:
                    button.click()
                    page.wait_for_function(
                        "() => document.getElementById('chart-alert-enable')"
                        ".textContent.trim() === 'Disable alerts for this chart'"
                    )
                response = response_info.value
                assert response.ok, f"POST /api/alerts/sources failed with {response.status()}"
                assert context.alert_pairs() == ["nse_delayed:NSE:TITAN"]
                # Bell icon visible when alerts enabled
                bell = page.locator("#chart-alert-icon")
                bell.wait_for(state="visible")
                assert bell.get_attribute("data-on") == "true"

                page.reload(wait_until="load")
                page.locator("details.chart-alert-panel summary").click()
                button = page.locator("#chart-alert-enable")
                button.wait_for(state="visible")
                wait_for_chart_init()
                assert button.text_content().strip() == "Disable alerts for this chart"
                assert context.alert_pairs() == ["nse_delayed:NSE:TITAN"]
                # Bell icon persists after reload (yellow when active)
                bell = page.locator("#chart-alert-icon")
                bell.wait_for(state="visible")
                assert bell.get_attribute("data-on") == "true"

                # Disabling must survive the reload too.
                with page.expect_response("**/api/alerts/sources", timeout=5000) as resp_info:
                    button.click()
                    resp = resp_info.value
                    assert resp.ok
                page.wait_for_function(
                    "() => document.getElementById('chart-alert-enable')"
                    ".textContent.trim() === 'Enable alerts for this chart'"
                )
                assert context.alert_pairs() == []
                # Bell icon visible but gray when alerts disabled
                bell = page.locator("#chart-alert-icon")
                bell.wait_for(state="visible")
                assert bell.get_attribute("data-on") == "false"

                page.reload(wait_until="load")
                page.locator("details.chart-alert-panel summary").click()
                button = page.locator("#chart-alert-enable")
                button.wait_for(state="visible")
                wait_for_chart_init()
                assert button.text_content().strip() == "Enable alerts for this chart"
                assert context.alert_pairs() == []
                # Bell icon stays visible but gray after reload
                bell = page.locator("#chart-alert-icon")
                bell.wait_for(state="visible")
                assert bell.get_attribute("data-on") == "false"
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

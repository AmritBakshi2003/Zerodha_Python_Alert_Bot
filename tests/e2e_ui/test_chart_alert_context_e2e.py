"""The chart's contextual alert line follows source + symbol."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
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
                page.route(
                    "**/api/chart/clock*",
                    lambda route: route.fulfill(
                        status=200,
                        json={
                            "market": {
                                "label": "Closed — weekend",
                                "state": "closed",
                                "now_ist": str(now),
                            }
                        },
                    ),
                )
                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                page.locator("#chart-source").wait_for(state="visible")

                def summary(source: str, symbol: str) -> str:
                    page.locator("#chart-source").select_option(source)
                    page.wait_for_timeout(300)
                    page.locator("#chart-symbol").select_option(symbol)
                    page.wait_for_timeout(700)
                    return (page.locator("#chart-alert-summary").text_content() or "").strip()

                nse = summary("nse_delayed", "NSE:TITAN")
                detail = page.locator("#chart-alert-detail").text_content() or ""
                assert "1 alerts today" in nse
                assert "Delayed NSE (NSE:TITAN)" in nse
                assert "Closed — weekend" in nse
                assert "1 buys / 0 sells" in detail
                assert "BUY @ ₹100.00" in detail
                assert "Delayed NSE (NSE:TITAN)" in detail
                assert "Closed — weekend" in detail

                crypto = summary("crypto_showcase", "LTC")
                detail = page.locator("#chart-alert-detail").text_content() or ""
                assert "1 alerts today" in crypto
                assert "Crypto showcase (LTC)" in crypto
                assert "Market open 24/7" in crypto
                assert "1 buys / 0 sells" in detail
                assert "BUY @ ₹100.00" in detail
                assert "Crypto showcase (LTC)" in detail
                assert "Market open 24/7" in detail
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)
            context.ui_alert_store.close()
            if context.news_store is not None:
                context.news_store.close()

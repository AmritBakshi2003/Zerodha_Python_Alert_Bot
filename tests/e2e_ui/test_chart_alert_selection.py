"""The chart alert line follows source and symbol, newest first."""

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
def test_alert_line_follows_source_and_symbol() -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        context = build_context(env_file=base / ".env", db_path=base / "alerts.db", port=port)
        assert context.ui_alert_store is not None
        now = pd.Timestamp.now(tz=IST).replace(second=0, microsecond=0)
        for source, symbol, side in (
            ("nse_delayed", "NSE:NIFTY 50", Side.BUY),
            ("crypto_showcase", "BTC", Side.SELL),
        ):
            context.ui_alert_store.record(
                SourceAlert(
                    source_id=source,
                    symbol=symbol,
                    side=side,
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
                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                page.locator("#chart-source").wait_for(state="visible")

                def shown(source: str, symbol: str) -> str:
                    page.locator("#chart-source").select_option(source)
                    page.wait_for_timeout(300)
                    page.locator("#chart-symbol").select_option(symbol)
                    page.wait_for_timeout(700)
                    return (page.locator("#chart-alert-feed").text_content() or "").strip()

                assert "SHOWCASE" in shown("crypto_showcase", "BTC")
                assert "NSE:NIFTY 50" in shown("nse_delayed", "NSE:NIFTY 50")
                assert shown("crypto_showcase", "ETH") == ""
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)
            context.ui_alert_store.close()

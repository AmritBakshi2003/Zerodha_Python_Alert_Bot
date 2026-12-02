"""The Latest alerts panel's watchlist toggle drives the watchlist endpoint."""

from __future__ import annotations

import json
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


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _watchlist_row(symbol: str) -> dict[str, object]:
    return {
        "symbol": symbol,
        "label": symbol.split(":", 1)[-1],
        "supported": True,
        "removable": True,
        "last": 100.0,
        "change_pct": 0.5,
        "sparkline": [99.0, 100.0],
        "age_text": "1m ago",
    }


@pytest.mark.e2e_ui
def test_watchlist_toggle_adds_and_removes_the_charted_pair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        context = build_context(env_file=base / ".env", db_path=base / "alerts.db", port=port)
        # The real watchlist fetches candles for every stored symbol. Mock the
        # endpoint so this test proves the button contract, not the provider.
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
                calls: list[tuple[str, dict[str, object]]] = []
                stored: list[str] = []

                def handle(route) -> None:
                    method = route.request.method
                    raw = route.request.post_data
                    body = json.loads(raw) if raw else {}
                    calls.append((method, body))
                    if method == "POST":
                        stored.append(str(body.get("symbol")))
                    elif method == "DELETE":
                        stored.clear()
                    route.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "source": body.get("source", "nse_delayed"),
                            "items": [_watchlist_row(symbol) for symbol in stored],
                            "checked_at": "10:30",
                        },
                    )

                page.route("**/api/chart/watchlist*", handle)
                page.goto(f"http://127.0.0.1:{port}/#/chart", wait_until="load")
                symbol_select = page.locator("#chart-symbol")
                symbol_select.wait_for(state="visible")
                page.wait_for_function(
                    "() => document.querySelectorAll('#chart-symbol option').length > 1"
                )
                symbol_select.select_option("NSE:INFY")

                # The buttons live inside the collapsed "Latest alerts" panel.
                page.locator("details.chart-alert-panel summary").click()
                toggle = page.locator("#chart-watchlist-toggle")
                toggle.wait_for(state="visible")
                assert toggle.text_content().strip() == "Add to Watchlist"

                toggle.click()
                page.wait_for_function(
                    "() => document.getElementById('chart-watchlist-toggle')"
                    ".textContent.trim() === 'Remove from Watchlist'"
                )
                assert calls[-1] == ("POST", {"source": "nse_delayed", "symbol": "NSE:INFY"})

                toggle.click()
                page.wait_for_function(
                    "() => document.getElementById('chart-watchlist-toggle')"
                    ".textContent.trim() === 'Add to Watchlist'"
                )
                assert calls[-1] == ("DELETE", {"source": "nse_delayed", "symbol": "NSE:INFY"})

                page.locator("#chart-source").select_option("demo")
                toggle.wait_for(state="hidden")
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)
            context.ui_alert_store.close()
            if context.news_store is not None:
                context.news_store.close()

"""The watchlist toggle updates the watchlist panel from localStorage.

Watchlist add/remove mutations no longer call the server. The panel
updates locally and click-to-chart keeps working.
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


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.mark.e2e_ui
def test_watchlist_toggle_updates_panel_locally_without_server_writes(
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
                write_calls: list[str] = []

                def handle(route) -> None:
                    method = route.request.method
                    if method in ("POST", "DELETE"):
                        write_calls.append(method)
                    route.fulfill(
                        status=200,
                        json={
                            "ok": True,
                            "source": "nse_delayed",
                            "items": [],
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

                # Clicking add must update the panel locally with no server write.
                toggle.click()
                page.wait_for_function(
                    "() => document.getElementById('chart-watchlist-toggle')"
                    ".textContent.trim() === 'Remove from Watchlist'"
                )
                # The added symbol must appear in the watchlist panel immediately.
                page.wait_for_function(
                    "() => document.querySelectorAll('#watchlist .watch-row').length === 1"
                )
                assert write_calls == [], "watchlist add must not POST to the server"

                toggle.click()
                page.wait_for_function(
                    "() => document.getElementById('chart-watchlist-toggle')"
                    ".textContent.trim() === 'Add to Watchlist'"
                )
                # The symbol must disappear from the watchlist panel immediately.
                page.wait_for_function(
                    "() => document.querySelectorAll('#watchlist .watch-row').length === 0"
                )
                assert write_calls == [], "watchlist remove must not DELETE from the server"

                page.locator("#chart-source").select_option("demo")
                toggle.wait_for(state="hidden")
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

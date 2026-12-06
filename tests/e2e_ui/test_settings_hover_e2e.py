"""Hover hints appear on a Settings field and vanish when the pointer leaves."""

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
def test_settings_hover_hint_shows_and_hides() -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        context = build_context(
            env_file=Path(raw) / ".env", db_path=Path(raw) / "alerts.db", port=port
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
                page.goto(f"http://127.0.0.1:{port}/#/settings", wait_until="load")
                field = page.locator("#settings-groups .field[data-tip]").first
                field.wait_for(state="visible")
                field.hover()
                tip = page.locator("#ui-tooltip")
                tip.wait_for(state="visible")
                assert (tip.inner_text() or "").strip()
                page.locator("#settings-title").hover()
                tip.wait_for(state="hidden")

                for selector, expected in (
                    ("#settings-save", "Saves your changes"),
                    ("#settings-check", "Checks your settings"),
                    ("#settings-groups button[data-tip]", "default"),
                ):
                    page.locator(selector).first.hover()
                    tip.wait_for(state="visible")
                    assert expected.lower() in (tip.inner_text() or "").lower(), selector
                    page.locator("#settings-title").hover()
                    tip.wait_for(state="hidden")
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
            if context.ui_alert_store is not None:
                context.ui_alert_store.close()
            if context.news_store is not None:
                context.news_store.close()

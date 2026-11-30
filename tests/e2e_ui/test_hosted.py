"""Playwright checks for the hosted (read-only) deployment (H1 / CP3).

These tests drive the real app with ``build_context(hosted=True)`` -- the same
shape Vercel gets -- and assert the three user-visible promises of hosted mode:

* the read-only banner is shown and the writable nav routes are hidden;
* the chart defaults to the offline demo replay and the live websocket is never
  opened;
* every mutating route answers a JSON 403 ``hosted_read_only`` instead of
  failing with a bare 500.

They are marked ``e2e_ui`` and excluded from the default pytest run (see
pyproject.toml). Run with ``pytest -m e2e_ui`` or ``pytest -o addopts=""``.
They skip cleanly when Playwright (or its Chromium build) is not installed.
"""

from __future__ import annotations

import logging
import socket
import threading
import time

import pytest

try:
    from playwright.sync_api import sync_playwright  # type: ignore[import]
except Exception:  # pragma: no cover - optional dependency
    sync_playwright = None  # type: ignore[assignment]

from kite_alerts.ui.app import build_context, create_app

logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _HostedServer:
    """Run the hosted app in a background thread."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self._thread: threading.Thread | None = None
        self._server = None
        self._context = None
        self._error: BaseException | None = None

    def start(self) -> None:
        def target() -> None:
            try:
                context = build_context(
                    env_file=".env",
                    port=self.port,
                    hosted=True,
                )
                self._context = context
                app = create_app(context)

                import uvicorn

                config = uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=self.port,
                    log_level="warning",
                    access_log=False,
                )
                server = uvicorn.Server(config)
                self._server = server
                server.run()
            except BaseException as exc:
                self._error = exc

        self._thread = threading.Thread(target=target, name="hosted-server", daemon=True)
        self._thread.start()

        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if self._error is not None:
                raise self._error
            try:
                conn = socket.create_connection(("127.0.0.1", self.port), timeout=0.3)
                conn.close()
                return
            except OSError:
                time.sleep(0.05)
        raise TimeoutError("hosted dashboard server did not start in time")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        context = self._context
        if context is not None:
            feed = getattr(context, "feed", None)
            if feed is not None:
                feed.stop()


@pytest.fixture(scope="module")
def hosted_server() -> _HostedServer:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    server = _HostedServer(_free_port())
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _chromium_or_skip():  # type: ignore[no-untyped-def]
    """Launch Chromium, or skip when it is not installed in this environment.

    Playwright's ``sync_playwright()`` refuses to start when an asyncio event
    loop is already running in the thread, so each test keeps its own instance
    and closes it in a ``finally`` block.
    """
    if sync_playwright is None:  # pragma: no cover - optional dependency
        pytest.skip("playwright not installed")
    try:
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"chromium is not available: {exc}")
    browser._kite_playwright = playwright  # keep the driver alive; closed below
    return browser


def _close(browser) -> None:  # type: ignore[no-untyped-def]
    playwright = getattr(browser, "_kite_playwright", None)
    try:
        browser.close()
    finally:
        if playwright is not None:
            playwright.stop()


@pytest.mark.e2e_ui
class TestHostedDashboard:
    def test_banner_and_read_only_routes_are_hidden(self, hosted_server: _HostedServer) -> None:
        browser = _chromium_or_skip()
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            page.goto(hosted_server.base_url, wait_until="load")
            page.locator("#hosted-banner").wait_for(state="visible")

            assert page.locator("body").evaluate("el => el.classList.contains('is-hosted')")
            text = page.locator("#hosted-banner").text_content() or ""
            assert "Read-only demo" in text

            for route in ("settings", "connect"):
                nav = page.locator(f'.side-nav a[data-route="{route}"]')
                assert nav.count() == 1
                assert not nav.is_visible(), f"{route} nav must be hidden in hosted mode"

            assert not errors, f"Console/page errors in hosted mode: {errors}"
        finally:
            _close(browser)

    def test_chart_uses_the_demo_source_and_never_opens_a_stream(
        self, hosted_server: _HostedServer
    ) -> None:
        browser = _chromium_or_skip()
        try:
            page = browser.new_page()
            opened: list[str] = []
            page.on("request", lambda request: opened.append(request.url))

            page.goto(hosted_server.base_url, wait_until="load")
            # The source options are populated asynchronously after /api/about
            # resolves. Waiting for visibility alone races on slower CI runners
            # and reads "" before the demo option is selected (PR #58 CI).
            page.wait_for_function(
                "() => document.getElementById('chart-source').value === 'demo'",
                timeout=10000,
            )
            assert page.locator("#chart-source").input_value() == "demo"

            options = page.locator("#chart-source option").evaluate_all(
                "els => els.map(el => el.value)"
            )
            assert options == ["demo"], options

            page.wait_for_timeout(1500)
            assert not any("/api/chart/stream" in url for url in opened), opened
            assert not any("/api/kite/" in url for url in opened), opened
            assert not page.locator("#watchlist-add").is_visible()
        finally:
            _close(browser)

    def test_mutating_routes_answer_a_json_403(self, hosted_server: _HostedServer) -> None:
        """The browser's own fetch to a mutating route gets the hosted message."""
        browser = _chromium_or_skip()
        try:
            page = browser.new_page()
            page.goto(hosted_server.base_url, wait_until="load")
            result = page.evaluate("""async () => {
                    const response = await fetch('/api/test-alert', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: '{}',
                    });
                    return {status: response.status, body: await response.json()};
                }""")
            assert result["status"] == 403, result
            assert result["body"]["code"] == "hosted_read_only", result
            assert result["body"]["ok"] is False, result
        finally:
            _close(browser)

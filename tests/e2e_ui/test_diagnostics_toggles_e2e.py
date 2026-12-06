"""The four Diagnostics rows start collapsed and open from their arrow button.

The health strip (which holds the pass/fail checklist), the pipeline stages, the
delivery details and the Status data panel each carry a local disclosure. Nothing
is persisted: a reload puts every row back to collapsed.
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
def test_diagnostics_rows_toggle_open_and_closed() -> None:
    if sync_playwright is None:
        pytest.skip("playwright not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        context = build_context(env_file=base / ".env", db_path=base / "alerts.db", port=port)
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
                page.goto(f"http://127.0.0.1:{port}/#dashboard", wait_until="load")
                ready = (
                    "() => document.querySelectorAll("
                    "'#diagnostics-health-checks .diagnostics-check').length === 6"
                )
                page.wait_for_function(ready)

                # The duplicate Health checklist card below Status data is gone (D7).
                assert page.locator("#diag-reasons").count() == 0
                assert page.locator("#diagnostics-checklist-toggle").count() == 0

                health_toggle = page.locator("#diagnostics-health-toggle")
                health_panel = page.locator("#diagnostics-health-checks")
                pipeline_toggle = page.locator("#diagnostics-pipeline-toggle")
                pipeline_panel = page.locator("#diagnostics-pipeline-steps")
                delivery_toggle = page.locator("#diagnostics-delivery-toggle")
                delivery_panel = page.locator("#diagnostics-delivery-body")
                data_toggle = page.locator("#diagnostics-data-toggle")
                data_panel = page.locator("#diagnostics-data-body")

                # Every row is closed on the first load.
                for toggle, panel in [
                    (health_toggle, health_panel),
                    (pipeline_toggle, pipeline_panel),
                    (delivery_toggle, delivery_panel),
                    (data_toggle, data_panel),
                ]:
                    assert toggle.get_attribute("aria-expanded") == "false"
                    assert not panel.is_visible()

                # The collapsed health strip still answers how many checks pass.
                verdict = page.locator("#diagnostics-health-verdict").text_content()
                assert "checks passing" in verdict or "All " in verdict
                # The collapsed pipeline still says what state it is in.
                summary = page.locator("#diagnostics-pipeline-summary").text_content().strip()
                assert summary
                assert summary != "—"
                # The collapsed delivery card still says pass/fail, not just "Delivery".
                delivery_summary = (
                    page.locator("#diagnostics-delivery-verdict").text_content().strip()
                )
                assert delivery_summary
                assert delivery_summary != "—"

                # Arrow button: opens, then closes again.
                health_toggle.click()
                assert health_toggle.get_attribute("aria-expanded") == "true"
                assert health_panel.is_visible()
                assert health_toggle.text_content().strip().startswith("Hide checks")
                checks = page.locator("#diagnostics-health-checks .diagnostics-check")
                assert checks.count() == 6
                assert (
                    page.locator("#diagnostics-health-checks .diagnostics-check.is-ok").count() > 0
                )
                failed = page.locator("#diagnostics-health-checks .diagnostics-check.is-error")
                message = "the bot is not running in this test, so a check must fail"
                assert failed.count() > 0, message
                # A failed check names the reason, not just a cross.
                hint = failed.first.locator(".diagnostics-check-hint").text_content()
                assert hint
                assert hint.strip()

                health_toggle.click()
                assert health_toggle.get_attribute("aria-expanded") == "false"
                assert not health_panel.is_visible()
                assert health_toggle.text_content().strip().startswith("Show checks")

                # Keyboard works too: Enter on the focused toggle opens and closes.
                health_toggle.focus()
                page.keyboard.press("Enter")
                assert health_toggle.get_attribute("aria-expanded") == "true"
                assert health_panel.is_visible()
                page.keyboard.press("Enter")
                assert health_toggle.get_attribute("aria-expanded") == "false"
                assert not health_panel.is_visible()

                # The pipeline lists its four stages only when expanded.
                pipeline_toggle.click()
                assert pipeline_toggle.get_attribute("aria-expanded") == "true"
                assert pipeline_panel.is_visible()
                assert page.locator("#diagnostics-pipeline-steps .diagnostics-step").count() == 4
                pipeline_toggle.click()
                assert not pipeline_panel.is_visible()

                # The delivery details open and close without losing the summary.
                delivery_toggle.click()
                assert delivery_toggle.get_attribute("aria-expanded") == "true"
                assert delivery_panel.is_visible()
                delivery_toggle.click()
                assert not delivery_panel.is_visible()
                assert page.locator("#diagnostics-delivery-verdict").is_visible()

                # The Status data panel lists all 18 rows only when expanded (11 original + 7 new).
                data_toggle.click()
                assert data_toggle.get_attribute("aria-expanded") == "true"
                assert data_panel.is_visible()
                assert data_toggle.text_content().strip().startswith("Hide status data")
                rows = page.locator("#diagnostics-data-body .diagnostics-item")
                assert rows.count() == 18
                labels = rows.locator(".diagnostics-label").all_text_contents()
                assert "Bot running" in labels
                assert "UI store" in labels
                assert "UI store reason" in labels
                assert "News store" in labels
                assert "News store reason" in labels
                assert "Source worker" in labels
                assert "Worker reason" in labels
                assert "News worker" in labels
                assert "News worker reason" in labels
                data_toggle.click()
                assert not data_panel.is_visible()

                # Nothing is remembered: a reload resets every row to collapsed.
                health_toggle.click()
                page.reload(wait_until="load")
                page.wait_for_function(ready)
                assert health_toggle.get_attribute("aria-expanded") == "false"
                assert not health_panel.is_visible()
                assert not pipeline_panel.is_visible()
                assert not delivery_panel.is_visible()
                assert not data_panel.is_visible()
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

"""A2: source alert settings take effect live and the first poll is immediate."""

from __future__ import annotations

import threading
from pathlib import Path

from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context
from kite_alerts.ui.multi_source_store import MultiSourceAlertStore


def test_worker_evaluates_before_the_first_interval(tmp_path: Path) -> None:
    called = threading.Event()

    def fetch(source: str) -> dict[str, list[object]]:
        called.set()
        return {}

    worker = SourceAlertWorker(
        store=MultiSourceAlertStore(tmp_path / "ui.db"),
        fetcher=fetch,
        sources=("nse_delayed",),
        interval_seconds=60,
    )
    thread = threading.Thread(target=worker._loop, daemon=True)
    thread.start()
    try:
        assert called.wait(3), "the worker must poll at startup, not after a full interval"
    finally:
        worker.stop()
        thread.join(timeout=3)


def test_reload_reconfigures_the_source_worker(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("KITE_ALERTS_ALERT_SOURCES=crypto_showcase\n", encoding="utf-8")
    context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
    assert context.source_alert_worker is not None
    assert context.source_alert_worker.sources == ("crypto_showcase",)

    env.write_text("", encoding="utf-8")
    context.reload()
    assert context.source_alert_worker is None

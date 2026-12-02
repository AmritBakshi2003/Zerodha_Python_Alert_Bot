"""Notifier hub calls on_delivered callback after delivery (U4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.unit.ui_support import make_alert

from kite_alerts.config.settings import NotifySettings
from kite_alerts.core.models import Side
from kite_alerts.notifiers.console import ConsoleNotifier
from kite_alerts.notifiers.dlq import DeadLetterLog
from kite_alerts.notifiers.hub import NotifierHub
from kite_alerts.observability.metrics import Metrics


class RecordingMetrics(Metrics):
    def __init__(self) -> None:
        self.calls: list[tuple[str, float, dict[str, Any]]] = []

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        self.calls.append(("inc", name, value, labels))

    def set_gauge(self, name: str, value: float, **labels: str) -> None:
        self.calls.append(("gauge", name, value, labels))

    def observe(self, name: str, value: float, **labels: str) -> None:
        self.calls.append(("observe", name, value, labels))


def test_hub_calls_on_delivered_after_success() -> None:
    """on_delivered is called with (dedup_key, channels, ok) after successful delivery."""
    delivered: list[tuple[str, list[str], bool]] = []

    def on_delivered(dedup_key: str, channels: list[str], ok: bool) -> None:
        delivered.append((dedup_key, channels, ok))

    hub = NotifierHub(
        [ConsoleNotifier()],
        settings=NotifySettings(channels=("console",)),
        metrics=RecordingMetrics(),
        dlq=DeadLetterLog(Path("/tmp/test_dlq.jsonl")),
        on_delivered=on_delivered,
    )
    hub.start()

    try:
        alert = make_alert(symbol="NSE:RELIANCE", side=Side.BUY, price=2500.0)
        hub.submit(alert)

        # Wait for delivery
        hub._queue.join()
    finally:
        hub.close()

    assert len(delivered) == 1
    dedup_key, channels, ok = delivered[0]
    assert dedup_key == alert.dedup_key
    assert "console" in channels
    assert ok is True


def test_hub_calls_on_delivered_after_failure() -> None:
    """on_delivered is called with ok=False when all channels fail."""
    delivered: list[tuple[str, list[str], bool]] = []

    def on_delivered(dedup_key: str, channels: list[str], ok: bool) -> None:
        delivered.append((dedup_key, channels, ok))

    hub = NotifierHub(
        [],
        settings=NotifySettings(channels=()),
        metrics=RecordingMetrics(),
        dlq=DeadLetterLog(Path("/tmp/test_dlq2.jsonl")),
        on_delivered=on_delivered,
    )
    hub.start()

    try:
        alert = make_alert(symbol="NSE:RELIANCE", side=Side.BUY, price=2500.0)
        hub.submit(alert)

        # Wait for delivery attempt
        hub._queue.join()
    finally:
        hub.close()

    assert len(delivered) == 1
    dedup_key, channels, ok = delivered[0]
    assert dedup_key == alert.dedup_key
    assert channels == []
    assert ok is False


def test_hub_on_delivered_is_optional() -> None:
    """NotifierHub works without on_delivered callback."""
    hub = NotifierHub(
        [ConsoleNotifier()],
        settings=NotifySettings(channels=("console",)),
        metrics=RecordingMetrics(),
        dlq=DeadLetterLog(Path("/tmp/test_dlq3.jsonl")),
    )
    hub.start()
    try:
        alert = make_alert(symbol="NSE:RELIANCE", side=Side.BUY, price=2500.0)
        hub.submit(alert)
        hub._queue.join()
    finally:
        hub.close()


def test_message_without_dedup_key_skips_callback() -> None:
    """on_delivered is not called for messages without a dedup_key."""
    calls: list[Any] = []

    def on_delivered(dedup_key: str, channels: list[str], ok: bool) -> None:
        calls.append((dedup_key, channels, ok))

    hub = NotifierHub(
        [ConsoleNotifier()],
        settings=NotifySettings(channels=("console",)),
        metrics=RecordingMetrics(),
        dlq=DeadLetterLog(Path("/tmp/test_dlq4.jsonl")),
        on_delivered=on_delivered,
    )
    hub.start()

    try:
        hub.send_text("system message", level="system")
        hub._queue.join()
    finally:
        hub.close()

    assert calls == []

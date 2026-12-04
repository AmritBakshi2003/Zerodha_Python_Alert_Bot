"""D4: pipeline stages and delivery health for the Diagnostics panel.

``/api/alerts/diagnostics`` gains ``notification_health`` (the bot's hub
counters) and ``db`` (alert store size). The dashboard must never invent a
delivery number: when the bot is not answering, the counts are ``None`` and a
plain-language ``detail`` explains why.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from kite_alerts.ui.status import (
    DELIVERY_CHANNEL_LIMIT,
    DELIVERY_NEEDS_BOT,
    DELIVERY_NO_COUNTERS,
    BotStatus,
    notification_health,
)
from unit.ui_support import make_client, make_context, make_settings


def bot(running: bool = True, notifications: dict[str, Any] | None = None) -> BotStatus:
    return BotStatus(
        running=running,
        label="Bot running" if running else "Bot not running",
        detail="",
        endpoint="http://127.0.0.1:9109/health",
        notifications=notifications,
        checked_at="16:10:48",
    )


class TestNotificationHealth:
    def test_not_running_never_fakes_zeros(self) -> None:
        health = notification_health(bot(running=False))
        assert health["available"] is False
        assert health["detail"] == DELIVERY_NEEDS_BOT
        for key in ("sent", "failed", "dead_letters", "dropped", "queue_depth", "attempted"):
            assert health[key] is None
        assert health["channels"] == []

    def test_running_without_counters_says_so(self) -> None:
        health = notification_health(bot(notifications=None))
        assert health["available"] is False
        assert health["detail"] == DELIVERY_NO_COUNTERS
        assert health["sent"] is None

    def test_hub_counters_are_passed_through(self) -> None:
        health = notification_health(
            bot(
                notifications={
                    "channels": ["console", "telegram"],
                    "queue_depth": 2,
                    "sent": 12,
                    "failed": 3,
                    "dead_letters": 1,
                    "dropped": 0,
                    "now": "2026-12-04T18:00:00+05:30",
                }
            )
        )
        assert health["available"] is True
        assert health["sent"] == 12
        assert health["failed"] == 3
        assert health["attempted"] == 15
        assert health["dead_letters"] == 1
        assert health["queue_depth"] == 2
        assert health["channels"] == ["console", "telegram"]
        # The hub's clock is not a delivery counter; it must not leak through.
        assert "now" not in health

    def test_junk_counters_become_unknown(self) -> None:
        health = notification_health(
            bot(notifications={"sent": "lots", "failed": -2, "dead_letters": None})
        )
        assert health["available"] is True
        assert health["sent"] is None
        assert health["failed"] is None
        assert health["attempted"] is None

    def test_channel_list_is_bounded(self) -> None:
        channels = [f"channel-{index}" for index in range(30)]
        health = notification_health(bot(notifications={"channels": channels}))
        assert len(health["channels"]) == DELIVERY_CHANNEL_LIMIT

    def test_non_dict_notifications_are_ignored(self) -> None:
        status = BotStatus(
            running=True,
            label="Bot running",
            detail="",
            endpoint="",
            notifications=["not", "a", "dict"],  # type: ignore[arg-type]
        )
        assert notification_health(status)["detail"] == DELIVERY_NO_COUNTERS


class TestDiagnosticsEndpoint:
    def _client(self, tmp_path: Path, probe: Any) -> Any:
        settings = make_settings(tmp_path / "alerts.db")
        context = make_context(settings, db_path=tmp_path / "alerts.db", probe=probe)
        return make_client(context)

    def test_offline_bot_reports_unknown_delivery(self, tmp_path: Path) -> None:
        with self._client(tmp_path, lambda _url, _timeout: None) as client:
            data = client.get("/api/alerts/diagnostics").json()
        assert data["notification_health"]["available"] is False
        assert data["notification_health"]["sent"] is None
        # The labelled UI store is created under the tmp dir, so it exists.
        assert data["db"]["path_exists"] is True
        assert isinstance(data["db"]["bytes"], int)
        assert data["db"]["bytes"] >= 0
        assert data["db"]["wal_bytes"] is not None

    def test_running_bot_reports_delivery_counts(self, tmp_path: Path) -> None:
        payload = {
            "status": "ok",
            "notifications": {
                "sent": 7,
                "failed": 1,
                "dead_letters": 0,
                "dropped": 0,
                "queue_depth": 0,
                "channels": ["console"],
            },
        }
        with self._client(tmp_path, lambda _url, _timeout: (200, payload)) as client:
            data = client.get("/api/alerts/diagnostics").json()
        health = data["notification_health"]
        assert health["available"] is True
        assert health["attempted"] == 8
        assert health["failed"] == 1
        assert data["bot_running"] is True

    def test_store_size_matches_the_labelled_store_file(self, tmp_path: Path) -> None:
        settings = make_settings(tmp_path / "alerts.db")
        context = make_context(
            settings, db_path=tmp_path / "alerts.db", probe=lambda _url, _timeout: None
        )
        store = context.ui_alert_store
        assert store is not None
        path = Path(store.path)
        expected = path.stat().st_size if path.exists() else 0
        with make_client(context) as client:
            data = client.get("/api/alerts/diagnostics").json()
        assert data["db"]["path_exists"] is True
        assert data["db"]["bytes"] == expected

    def test_payload_is_bounded_and_carries_no_secrets(self, tmp_path: Path) -> None:
        payload = {
            "status": "ok",
            "notifications": {"sent": 1, "failed": 0, "channels": ["telegram"]},
        }
        with self._client(tmp_path, lambda _url, _timeout: (200, payload)) as client:
            data = client.get("/api/alerts/diagnostics").json()
        blob = json.dumps(data).lower()
        assert len(json.dumps(data)) <= 2048
        for marker in ("api_key", "api_secret", "access_token", "dummy-secret", "dummy-token"):
            assert marker not in blob


@pytest.mark.parametrize("key", ["sent", "failed", "dead_letters", "dropped", "queue_depth"])
def test_every_counter_is_an_int_or_none(key: str) -> None:
    health = notification_health(bot(notifications={key: 4}))
    assert health[key] in (4, None)


def test_store_block_without_a_path_is_unknown() -> None:
    from kite_alerts.ui.routes.alerts import _store_block

    assert _store_block(None) == {"path_exists": False, "bytes": None, "wal_bytes": None}

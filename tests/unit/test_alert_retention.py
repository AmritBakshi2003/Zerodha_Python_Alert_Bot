"""A4 + M7: retention, two-day history window and configured session are enforced."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from kite_alerts.config.settings import StrategyParams
from kite_alerts.core.calendar import SessionWindow
from kite_alerts.core.clock import IST
from kite_alerts.core.models import Alert, Side
from kite_alerts.engine.engine import Engine
from kite_alerts.persistence.store import SqliteAlertStore
from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_store import MultiSourceAlertStore
from unit.ui_support import BASE_URL, DashboardClient


def test_engine_exposes_the_retention_prune() -> None:
    store = MagicMock()
    store.prune.return_value = 4
    engine = Engine(
        params_for=lambda _symbol: StrategyParams(),
        store=store,
        sink=MagicMock(),
        calendar=MagicMock(),
    )
    assert engine.prune_history() == 4
    store.prune.assert_called_once_with()


def test_history_hides_alerts_older_than_the_two_day_window(tmp_path: Path) -> None:
    path = tmp_path / "bot.db"
    store = SqliteAlertStore(path)
    now = pd.Timestamp.now(tz=IST)
    for days in (0, 2, 10):
        store.record_alert(
            Alert(
                symbol="NSE:TEST",
                side=Side.BUY,
                ts=now - pd.Timedelta(days=days),
                price=100.0,
                reasons=("test",),
                rules_used=("ema_cross",),
                rules_available=1,
            )
        )
    store.close()

    context = build_context(env_file=tmp_path / ".env", db_path=path)
    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        data = client.get("/api/alerts/history").json()
    # The window is the current + previous IST day, so only today's alert survives.
    assert data["total"] == 1
    assert data["items"][0]["ts"][:10] == str(now.date())


def test_source_worker_uses_the_configured_session(tmp_path: Path) -> None:
    session = SessionWindow.parse("10:00", "15:00")
    worker = SourceAlertWorker(
        store=MultiSourceAlertStore(tmp_path / "ui.db"),
        fetcher=lambda _source: {},
        sources=("nse_delayed",),
        session=session,
    )
    assert worker.session.open_time == session.open_time

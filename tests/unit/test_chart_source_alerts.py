"""Selecting a labelled chart source activates its alert lane for the session."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient


def _candles() -> dict[str, list[dict[str, object]]]:
    count = 80
    # Relative to "now" so the row is inside the labelled-alert retention
    # window (current + previous IST day) no matter when the suite runs.
    end = pd.Timestamp.now(tz="Asia/Kolkata").floor("min")
    idx = pd.date_range(end, periods=count, freq="min", tz="Asia/Kolkata")
    close = [100.0] * (count - 1) + [110.0]
    return {
        "BTC": [
            {
                "time": int(ts.timestamp()),
                "open": value,
                "high": value + 1,
                "low": value - 1,
                "close": value,
                "volume": 1000,
            }
            for ts, value in zip(idx, close, strict=False)
        ]
    }


def test_chart_selection_activates_crypto_alerts(tmp_path: Path) -> None:
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    assert context.source_alert_worker is None
    # The route starts the worker, whose first pass runs immediately. Keep that
    # pass offline and empty so the assertion below is about the manual step
    # only and never races a real Binance request.
    context._source_candles = lambda _source: {}

    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        response = client.post(
            "/api/alerts/sources", json={"source": "crypto_showcase", "enabled": True}
        )
        assert response.status_code == 200, response.text
        assert response.json()["active"] == ["crypto_showcase"]

    assert context.source_alert_worker is not None
    context.source_alert_worker.fetcher = lambda _source: _candles()
    assert context.source_alert_worker.step() == 1
    rows = (
        context.ui_alert_store.chart_alerts("crypto_showcase", "BTC")
        if context.ui_alert_store
        else []
    )
    assert len(rows) == 1
    assert rows[0]["badge"] == "SHOWCASE"

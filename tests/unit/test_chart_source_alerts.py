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


SYMBOL = "NSE:NIFTY 50"


def test_disabling_clears_every_nse_lane_for_the_symbol(tmp_path: Path) -> None:
    """``nse_live`` and ``nse_delayed`` are one logical pair for the chart.

    A pair can have been stored under ``nse_live`` while the live lane served,
    and ``resolve_alert_source`` later falls back to ``nse_delayed`` (or the
    user switched the chart source). Disabling must clear the pair regardless
    of which spelling is stored, otherwise a refresh re-enables the button.
    """
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    context.runtime_alert_pairs.add(("nse_live", SYMBOL))
    context.runtime_alert_pairs.add(("nse_delayed", SYMBOL))

    context.disable_alert_pair("nse_delayed", SYMBOL)

    assert context.alert_pairs() == []


def test_enabling_never_stores_two_nse_lanes_for_one_symbol(tmp_path: Path) -> None:
    """Opting in twice must be idempotent, not add a second lane spelling."""
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    context.runtime_alert_pairs.add(("nse_live", SYMBOL))

    context.enable_alert_pair("nse_delayed", SYMBOL)

    labelled = [pair for pair in context.alert_pairs() if pair.endswith(SYMBOL)]
    assert len(labelled) == 1


def test_http_disable_forgets_any_nse_lane_for_the_symbol(tmp_path: Path) -> None:
    """The dashboard's disable call must leave the server with no pair at all."""
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    context._source_candles = lambda _source: {}
    # Stale lane from a session where the live feed was available.
    context.runtime_alert_pairs.add(("nse_live", SYMBOL))

    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        response = client.post(
            "/api/alerts/sources",
            json={"source": "nse_delayed", "symbol": SYMBOL, "enabled": False},
        )
        assert response.status_code == 200, response.text
        assert response.json()["pairs"] == []
        assert client.get("/api/alerts/sources").json()["pairs"] == []

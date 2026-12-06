"""CP1 data quality: change base, candle sanity and the freshness text."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from kite_alerts.core.clock import IST
from kite_alerts.ui.chart.types import Candle
from unit.ui_support_c3 import FakeSource, make_chart_client, make_chart_context


def _candle(day: int, minute: int, close: float) -> Candle:
    stamp = dt.datetime(2026, 11, day, 9, minute, tzinfo=IST)
    return Candle(
        time=int(stamp.timestamp()),
        open=close,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=1000.0,
    )


def _two_sessions(*, poison: Candle | None = None) -> tuple[Candle, ...]:
    friday = tuple(_candle(16, 15 + index * 5, 100.0) for index in range(6))
    latest = tuple(_candle(17, 15 + index * 5, 110.0) for index in range(6))
    if poison is not None:
        latest = (*latest[:3], poison, *latest[4:])
    return friday + latest


class TestChartCandles:
    def test_outlier_is_dropped_and_reported(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions(poison=_candle(17, 30, 5_000.0))
        context, _ = make_chart_context(tmp_path, fake=fake)
        with make_chart_client(context) as client:
            body = client.get(
                "/api/chart/candles",
                params={"source": "nse_delayed", "symbol": "NSE:TEST", "interval": "5m"},
            ).json()
        closes = [row["close"] for row in body["candles"]]
        assert 5_000.0 not in closes
        assert body["freshness"]["quality"]["dropped"] == 1
        assert body["freshness"]["quality"]["text"] == "data quality: 1 candles ignored"

    def test_clean_series_reports_no_drops(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions()
        context, _ = make_chart_context(tmp_path, fake=fake)
        with make_chart_client(context) as client:
            body = client.get(
                "/api/chart/candles",
                params={"source": "nse_delayed", "symbol": "NSE:TEST", "interval": "5m"},
            ).json()
        assert body["freshness"]["quality"] == {"dropped": 0, "text": ""}


class TestWatchlist:
    def test_uses_previous_session_close_and_counts_drops(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions(poison=_candle(17, 30, 5_000.0))
        context, _ = make_chart_context(tmp_path, fake=fake)
        context.chart.add_watchlist("nse_delayed", "NSE:TEST")
        with make_chart_client(context) as client:
            body = client.get("/api/chart/watchlist", params={"source": "nse_delayed"}).json()
        item = body["items"][0]
        assert item["change_pct"] == pytest.approx(10.0)
        assert item["change_approx"] is False
        assert item["dropped"] == 1

    def test_single_session_is_labelled_approx(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = tuple(_candle(17, 15 + index, 100.0 + index) for index in range(6))
        context, _ = make_chart_context(tmp_path, fake=fake)
        context.chart.add_watchlist("nse_delayed", "NSE:TEST")
        with make_chart_client(context) as client:
            body = client.get("/api/chart/watchlist", params={"source": "nse_delayed"}).json()
        item = body["items"][0]
        # The daily helper sees one session too, so the fallback is the open.
        assert item["change_pct"] == pytest.approx(5.0)
        assert item["change_approx"] is True

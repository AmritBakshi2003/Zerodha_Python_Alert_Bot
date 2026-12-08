"""Projection maths, tier gating, state machine and the read-only endpoint."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pytest

from kite_alerts.core.calendar import TradingCalendar
from kite_alerts.core.clock import IST
from kite_alerts.ui.chart.projection import (
    ProjectionInputs,
    build_projection,
    calibration_self_check,
    range_for,
    robust_sigma,
    tier1_gate,
)
from kite_alerts.ui.chart.types import Candle
from unit.ui_support_c3 import make_chart_client, make_chart_context


def _weekdays(count: int, start: dt.date = dt.date(2026, 9, 1)) -> list[dt.date]:
    days: list[dt.date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += dt.timedelta(days=1)
    return days


def _walk(
    *,
    seed: int,
    sessions: int = 45,
    bars: int = 75,
    sigma: float = 0.001,
    fat_tail: bool = False,
    flat: bool = False,
    trend: bool = False,
) -> tuple[Candle, ...]:
    rng = np.random.default_rng(seed)
    candles: list[Candle] = []
    close = 100.0
    for day in _weekdays(sessions):
        for index in range(bars):
            moment = dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST) + dt.timedelta(
                minutes=5 * index
            )
            previous = close
            if flat:
                close = 100.0
            elif trend:
                close = close * math.exp(0.0005 + float(rng.normal(0.0, 0.0002)))
            else:
                shock = (
                    float(rng.standard_t(2)) * sigma if fat_tail else float(rng.normal(0.0, sigma))
                )
                close = close * math.exp(shock)
            high = max(previous, close) * 1.0005
            low = min(previous, close) * 0.9995
            candles.append(
                Candle(
                    time=int(moment.timestamp()),
                    open=previous,
                    high=high,
                    low=low,
                    close=close,
                    volume=1000.0,
                )
            )
    return tuple(candles)


class TestRangeMaths:
    def test_zero_bars_gives_a_zero_width_band(self) -> None:
        bands = range_for(100.0, 0.001, 0.0, 1.2816)
        assert bands["low"] == pytest.approx(100.0)
        assert bands["high"] == pytest.approx(100.0)

    def test_eighty_percent_is_wider_than_fifty(self) -> None:
        eighty = range_for(100.0, 0.001, 25.0, 1.2816)
        fifty = range_for(100.0, 0.001, 25.0, 0.6745)
        assert eighty["low"] < fifty["low"] < 100.0 < fifty["high"] < eighty["high"]

    def test_robust_sigma_ignores_a_single_huge_return(self) -> None:
        returns = [0.001, -0.001, 0.001, -0.001, 0.001, -0.001, 0.5]
        assert robust_sigma(returns) is not None
        assert robust_sigma(returns) < 0.01


class TestCalibration:
    def test_nominal_coverage_is_within_five_points(self) -> None:
        candles = _walk(seed=7)
        report = calibration_self_check(candles, TradingCalendar())
        assert report["enough_history"] is True
        rate = report["contained"] / report["total"]
        assert 0.75 <= rate <= 0.85
        assert "target 80%" in report["text"]

    def test_fat_tails_stay_honest(self) -> None:
        candles = _walk(seed=11, fat_tail=True)
        report = calibration_self_check(candles, TradingCalendar())
        rate = report["contained"] / report["total"]
        assert rate < 0.80
        assert "target 80%" in report["text"]
        assert "guaranteed" not in report["text"].lower()

    def test_short_history_says_not_enough(self) -> None:
        candles = _walk(seed=3, sessions=5)
        report = calibration_self_check(candles, TradingCalendar())
        assert report["enough_history"] is False
        assert report["text"] == "not enough history"


class TestTierGate:
    def test_no_metadata_means_tier_zero(self) -> None:
        assert tier1_gate(None)["allowed"] is False

    def test_each_condition_is_required(self) -> None:
        base = {
            "trained_at": "2026-11-01T16:00:00",
            "n_samples": 50,
            "beats_naive": True,
            "placeholders": [],
            "calibrated": True,
        }
        assert tier1_gate(base)["allowed"] is True
        for key, value in (
            ("trained_at", ""),
            ("n_samples", 49),
            ("beats_naive", False),
            ("placeholders", ["news_sentiment"]),
            ("calibrated", False),
        ):
            candidate = dict(base)
            candidate[key] = value
            assert tier1_gate(candidate)["allowed"] is False, key


class TestStateMachine:
    def _build(self, candles: tuple[Candle, ...], now: dt.datetime, **kwargs: object):
        return build_projection(
            ProjectionInputs(
                candles=candles,
                calendar=TradingCalendar(),
                now=now,
                session_based=bool(kwargs.get("session_based", True)),
                stale=bool(kwargs.get("stale", False)),
                stale_note=str(kwargs.get("stale_note", "")),
                benchmark_return=None,
                outcomes=(),
                model_meta=None,
            )
        )

    def test_unsupported_for_a_non_session_source(self) -> None:
        now = dt.datetime(2026, 11, 3, 10, 30, tzinfo=IST)
        body = self._build((), now, session_based=False)
        assert body["state"] == "unsupported"
        assert body["ranges"] is None
        assert body["tier"] == "VOLATILITY RANGE (not a prediction)"

    def test_market_closed_on_a_weekend(self) -> None:
        candles = _walk(seed=2, sessions=10)
        body = self._build(candles, dt.datetime(2026, 11, 21, 11, 0, tzinfo=IST))
        assert body["state"] == "market_closed"
        assert body["ranges"] is None

    def test_opening_state_in_the_first_fifteen_minutes(self) -> None:
        candles = _walk(seed=2, sessions=45)
        body = self._build(candles, dt.datetime(2026, 11, 3, 9, 20, tzinfo=IST))
        assert body["state"] == "opening"

    def test_choppy_when_adx_is_below_eighteen(self) -> None:
        candles = _walk(seed=2, sessions=20, flat=True)
        body = self._build(candles, dt.datetime(2026, 11, 3, 10, 30, tzinfo=IST))
        assert body["state"] == "choppy"

    def test_insufficient_data(self) -> None:
        candles = _walk(seed=2, sessions=1, bars=10)
        body = self._build(candles, dt.datetime(2026, 11, 3, 10, 30, tzinfo=IST))
        assert body["state"] == "insufficient_data"

    def test_ok_for_a_trending_series(self) -> None:
        candles = _walk(seed=2, sessions=45, trend=True)
        body = self._build(candles, dt.datetime(2026, 11, 3, 10, 30, tzinfo=IST))
        assert body["state"] == "ok"
        assert body["ranges"]["80"]["low"] < body["current"] < body["ranges"]["80"]["high"]
        assert body["calibration"] is not None
        assert any(item["placeholder"] for item in body["why"])

    def test_stale_is_flagged(self) -> None:
        candles = _walk(seed=2, sessions=45)
        body = self._build(
            candles,
            dt.datetime(2026, 11, 3, 10, 30, tzinfo=IST),
            stale=True,
            stale_note="provider is stale",
        )
        assert body["state"] == "stale"
        assert body["degraded_reason"] == "provider is stale"


class TestProjectionEndpoint:
    def test_contract_and_badge(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 10:30")
        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/projection",
                params={"source": "nse_delayed", "symbol": "NSE:TEST", "interval": "5m"},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["tier_id"] == "tier0"
        assert body["tier"] == "VOLATILITY RANGE (not a prediction)"
        assert "VERIFIED" not in body["tier"]
        assert body["notice"] == "estimate, not advice"
        assert body["badge"] == "DELAYED"
        assert body["source"] == "nse_delayed"
        assert body["as_of"].startswith("2026-11-16")
        assert isinstance(body["as_of_epoch"], (int, float))
        assert "data_age_seconds" in body
        assert body["state"] in {
            "ok",
            "opening",
            "range_only",
            "choppy",
            "insufficient_data",
            "market_closed",
            "stale",
            "unsupported",
            "unavailable",
        }

    def test_non_session_source_is_unsupported_not_an_error(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 10:30")
        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/projection",
                params={"source": "crypto_showcase", "symbol": "BTC/USDT"},
            )
        assert response.status_code == 200
        assert response.json()["state"] == "unsupported"

    def test_bad_interval_is_a_json_422(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 10:30")
        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/projection",
                params={"source": "nse_delayed", "symbol": "NSE:TEST", "interval": "nope"},
            )
        assert response.status_code == 422
        assert response.json()["code"] == "invalid"

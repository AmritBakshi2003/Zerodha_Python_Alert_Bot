"""Grid-EOD and deterministic insights: contracts and evidence integrity."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from kite_alerts.core.clock import IST
from kite_alerts.ui.chart.insights import MAX_INSIGHTS, build_insights
from kite_alerts.ui.chart.types import Candle
from unit.ui_support_c3 import FakeSource, make_chart_client, make_chart_context


def _candle(day: int, minute: int, close: float) -> Candle:
    stamp = dt.datetime(2026, 11, day, 9, 15, tzinfo=IST) + dt.timedelta(minutes=minute)
    return Candle(
        time=int(stamp.timestamp()),
        open=close,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=1000.0,
    )


def _two_sessions() -> tuple[Candle, ...]:
    prior = tuple(_candle(16, 15 + index * 5, 100.0) for index in range(12))
    latest = tuple(_candle(17, 15 + index * 5, 105.0) for index in range(12))
    return prior + latest


class TestInsightTemplates:
    def _full(self) -> dict:
        return {
            "symbol": "NSE:TEST",
            "signal": {"summary": "2 of 3 agree (bullish)"},
            "market": {"state": "open"},
            "freshness": {"age_seconds": 60, "quality": {"dropped": 0, "text": ""}},
            "alert_count": 4,
            "win_rate": {"total_alerts": 6, "wins": 4, "win_rate_pct": 66.7},
            "sector": {
                "name": "Banking",
                "change_pct": 1.2,
                "breadth_pct": 80.0,
                "coverage": 5,
                "total": 6,
            },
            "news": [
                {"source": "one", "sentiment": "BULLISH"},
                {"source": "two", "sentiment": "BEARISH"},
            ],
            "as_of": "2026-11-17 12:00:00",
        }

    def test_at_most_three_insights(self) -> None:
        body = build_insights(self._full())
        assert len(body["insights"]) == MAX_INSIGHTS
        assert body["state"] == "ok"

    def test_every_insight_has_evidence_and_a_link(self) -> None:
        body = build_insights(self._full())
        for insight in body["insights"]:
            assert insight["link"].startswith("#")
            assert insight["evidence"]
            for item in insight["evidence"]:
                assert set(item) == {"what", "value", "source", "age"}
                assert str(item["value"]) != ""

    def test_no_data_emits_nothing(self) -> None:
        body = build_insights({"symbol": "NSE:TEST"})
        assert body["insights"] == []
        assert body["state"] == "insufficient_data"
        assert body["degraded_reason"]

    def test_data_quality_insight_only_when_needed(self) -> None:
        inputs = self._full()
        inputs["freshness"]["quality"] = {"dropped": 2, "text": "data quality: 2 candles ignored"}
        body = build_insights(inputs)
        # Signal, sector and win rate fill the three slots first.
        assert all(item["id"] != "data_quality" for item in body["insights"])
        sparse = {key: inputs[key] for key in ("symbol", "freshness")}
        body = build_insights(sparse)
        assert body["insights"][0]["id"] == "data_quality"


class TestGridEndpoint:
    def test_contract_and_tier(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions()
        context, _ = make_chart_context(tmp_path, fake=fake, clock_value="2026-11-17 12:00")
        context.chart.add_watchlist("nse_delayed", "NSE:TEST")
        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/grid-eod", params={"source": "nse_delayed", "interval": "5m"}
            )
        assert response.status_code == 200
        body = response.json()
        assert body["badge"] == "DELAYED"
        assert body["notice"] == "estimate, not advice"
        assert 1 <= len(body["cards"]) <= 6
        card = body["cards"][0]
        assert card["symbol"] == "NSE:TEST"
        assert "sparkline" in card
        assert card["tier_id"] == "tier0"
        assert set(card["ranges"] or {}) >= {"50", "80", "remaining_bars"}
        assert card["delta_atr_multiple"] is None or isinstance(
            card["delta_atr_multiple"], (int, float)
        )

    def test_caps_the_grid_at_six(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions()
        context, _ = make_chart_context(tmp_path, fake=fake, clock_value="2026-11-17 12:00")
        for index in range(8):
            context.chart.add_watchlist("nse_delayed", f"NSE:S{index}")
        with make_chart_client(context) as client:
            body = client.get("/api/chart/grid-eod", params={"source": "nse_delayed"}).json()
        assert len(body["cards"]) <= 6


class TestInsightsEndpoint:
    def test_returns_evidence(self, tmp_path: Path) -> None:
        fake = FakeSource()
        fake.candles = _two_sessions()
        context, _ = make_chart_context(tmp_path, fake=fake, clock_value="2026-11-17 12:00")
        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/insights",
                params={"source": "nse_delayed", "symbol": "NSE:TEST"},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["symbol"] == "NSE:TEST"
        assert body["state"] in {"ok", "insufficient_data"}
        for insight in body["insights"]:
            assert insight["evidence"]
            assert insight["link"].startswith("#")

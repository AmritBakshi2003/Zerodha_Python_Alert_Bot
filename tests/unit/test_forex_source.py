"""Phase 3: the no-key ``forex`` source, its buffer and its dynamic badge.

Every provider call is injected, so these tests never touch the network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from kite_alerts.core.models import Alert, Side
from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context
from kite_alerts.ui.chart.forex_source import ForexSource, rates_to_candles
from kite_alerts.ui.chart.service import ChartService
from kite_alerts.ui.chart.symbols import (
    FOREX_SYMBOLS,
    forex_symbols,
    resolve_forex_symbol,
)
from kite_alerts.ui.chart.types import SourceError
from kite_alerts.ui.multi_source_alerts import SOURCE_PROFILES, evaluate_frame
from kite_alerts.ui.multi_source_store import MultiSourceAlertStore

NOW = 1_796_055_000.0


class _Response:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _payload(value: float = 92.5, *, when: float = NOW) -> dict[str, Any]:
    return {"source": "USD", "target": "INR", "value": value, "time": int(when * 1000)}


def _history(start: float = NOW - 17 * 60, count: int = 16) -> pd.DataFrame:
    index = pd.date_range(pd.Timestamp(start, unit="s", tz="UTC"), periods=count, freq="min")
    closes = [90.0 + position * 0.05 for position in range(count)]
    return pd.DataFrame(
        {
            "open": closes,
            "high": [value + 0.02 for value in closes],
            "low": [value - 0.02 for value in closes],
            "close": closes,
            "volume": [0.0] * count,
        },
        index=index,
    )


def _empty_history(*_args: Any, **_kwargs: Any) -> pd.DataFrame:
    return pd.DataFrame()


def _source(
    *,
    now: float = NOW,
    http_get: Any = None,
    history: Any = None,
    live_ttl: float = 10.0,
) -> ForexSource:
    return ForexSource(
        now=lambda: now,
        http_get=http_get or (lambda *args, **kwargs: _Response(_payload())),
        history=history if history is not None else (lambda *args, **kwargs: _history()),
        live_ttl=live_ttl,
    )


class TestSymbols:
    def test_four_inr_pairs_are_offered_with_yahoo_tickers(self) -> None:
        assert [info.symbol for info in forex_symbols()] == [
            "USDINR",
            "EURINR",
            "JPYINR",
            "GBPINR",
        ]
        for info in FOREX_SYMBOLS:
            assert "/" in info.label
            assert info.provider_symbol.endswith("=X")
            assert info.supported

    def test_slashes_are_accepted_and_removed(self) -> None:
        assert resolve_forex_symbol("USD/INR").symbol == "USDINR"
        assert resolve_forex_symbol(" eur-inr ").symbol == "EURINR"

    def test_an_unknown_pair_is_refused_with_a_reason(self) -> None:
        info = resolve_forex_symbol("AUDINR")
        assert info.supported is False
        assert "USD/INR" in info.reason


class TestRateBuffer:
    def test_samples_are_grouped_into_minute_ohlc(self) -> None:
        candles = rates_to_candles([(60.0, 100.0), (70.0, 105.0), (80.0, 99.0), (125.0, 101.0)])
        assert len(candles) == 2
        first, second = candles
        assert first.time == 60
        assert (first.open, first.high, first.low, first.close) == (100.0, 105.0, 99.0, 99.0)
        assert second.time == 120
        assert second.open == second.close == 101.0
        assert first.volume == second.volume == 0.0

    def test_an_empty_buffer_has_no_candles(self) -> None:
        assert rates_to_candles([]) == ()


class TestBadgeAndFetch:
    def test_a_fresh_provider_rate_is_live(self) -> None:
        source = _source(
            http_get=lambda *args, **kwargs: _Response(_payload(when=NOW - 90)),
        )
        assert source.badge == "DELAYED"  # nothing fetched yet
        series = source.fetch("USDINR", 1, None)
        assert series.candles
        assert source.badge == "LIVE"
        assert "Live forex" in source.notice
        assert series.provider_interval == 1
        assert series.delay_seconds == pytest.approx(60.0)

    def test_an_old_provider_rate_stays_delayed(self) -> None:
        source = _source(
            http_get=lambda *args, **kwargs: _Response(_payload(when=NOW - 600)),
        )
        source.fetch("USDINR", 1, None)
        assert source.badge == "DELAYED"
        assert "delayed" in source.notice.lower()

    def test_seeded_history_alone_is_never_live(self) -> None:
        def fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("offline")

        source = _source(http_get=fail)
        series = source.fetch("USDINR", 1, None)
        assert series.candles
        assert source.badge == "DELAYED"

    def test_provider_failure_without_any_history_raises(self) -> None:
        def fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("offline")

        source = _source(http_get=fail, history=_empty_history)
        with pytest.raises(SourceError) as caught:
            source.fetch("USDINR", 1, None)
        assert "unavailable" in caught.value.message

    def test_rate_limited_status_has_retry_after(self) -> None:
        source = _source(
            http_get=lambda *args, **kwargs: _Response({}, status_code=429),
            history=_empty_history,
        )
        with pytest.raises(SourceError) as caught:
            source.fetch("USDINR", 1, None)
        assert caught.value.code == "rate_limited"
        assert caught.value.retry_after > 0

    def test_unreadable_and_useless_payloads_do_not_leak_the_body(self) -> None:
        for payload in (ValueError("bad json"), {"error": "secret token abc"}, [1, 2, 3]):
            source = _source(
                http_get=lambda *args, _p=payload, **kwargs: _Response(_p),
                history=_empty_history,
            )
            with pytest.raises(SourceError) as caught:
                source.fetch("USDINR", 1, None)
            assert "abc" not in str(caught.value)

    def test_the_provider_is_throttled_between_requests(self) -> None:
        calls: list[int] = []

        def http_get(*_args: Any, **_kwargs: Any) -> _Response:
            calls.append(1)
            return _Response(_payload())

        source = _source(http_get=http_get)
        source.fetch("USDINR", 1, None)
        source.fetch("USDINR", 1, None)
        assert len(calls) == 1

    def test_five_and_fifteen_minute_charts_resample_the_minute_buffer(self) -> None:
        source = _source()
        minutes = source.fetch("EURINR", 1, None).candles
        five = source.fetch("EURINR", 5, None)
        fifteen = source.fetch("EURINR", 15, None)
        assert len(five.candles) < len(minutes)
        assert len(fifteen.candles) < len(five.candles)
        assert five.provider_interval == 1
        assert fifteen.provider_interval == 1

    def test_an_unknown_symbol_is_rejected_before_any_request(self) -> None:
        source = _source(http_get=lambda *args, **kwargs: pytest.fail("no call"))
        with pytest.raises(SourceError) as caught:
            source.fetch("AUDINR", 1, None)
        assert caught.value.code == "unsupported_symbol"


def _frame(n: int = 60) -> pd.DataFrame:
    index = pd.date_range("2026-11-29 09:15", periods=n, freq="min", tz="Asia/Kolkata")
    return pd.DataFrame(
        {
            "open": range(100, 100 + n),
            "high": range(101, 101 + n),
            "low": range(99, 99 + n),
            "close": range(100, 100 + n),
            "volume": [1000] * n,
            "oi": [0] * n,
        },
        index=index,
    )


def _alert() -> Alert:
    return Alert(
        symbol="USDINR",
        side=Side.BUY,
        ts=pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata"),
        price=92.5,
        reasons=("EMA fast crossed above slow",),
        rules_used=("ema_cross", "rsi_zone"),
        rules_available=3,
    )


class TestProfileAndAlertLabel:
    def test_the_profile_uses_the_three_market_rules_without_orb_or_oi(self) -> None:
        profile = SOURCE_PROFILES["forex"]
        assert profile.badge == "LIVE"
        assert set(profile.rule_ids) == {"ema_cross", "rsi_zone", "macd"}
        assert profile.min_agree == 2
        assert "24" in profile.market

    def test_an_explicit_badge_overrides_the_profile(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import kite_alerts.ui.multi_source_alerts as mod

        monkeypatch.setattr(mod, "evaluate", lambda *args, **kwargs: _alert())
        live = evaluate_frame("forex", "USDINR", _frame())
        delayed = evaluate_frame("forex", "USDINR", _frame(), badge="DELAYED")
        assert live is not None
        assert delayed is not None
        assert live.badge == "LIVE"
        assert delayed.badge == "DELAYED"
        assert delayed.as_dict()["badge"] == "DELAYED"

    def test_the_worker_persists_the_badge_from_its_resolver(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import kite_alerts.ui.multi_source_alerts as mod

        monkeypatch.setattr(mod, "evaluate", lambda *args, **kwargs: _alert())
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        rows = [
            {
                "time": int(pd.Timestamp("2026-11-30 09:15", tz="Asia/Kolkata").timestamp()),
                "open": 92.1,
                "high": 92.2,
                "low": 92.0,
                "close": 92.15,
                "volume": 0,
            },
            {
                "time": int(pd.Timestamp("2026-11-30 09:16", tz="Asia/Kolkata").timestamp()),
                "open": 92.15,
                "high": 92.3,
                "low": 92.1,
                "close": 92.25,
                "volume": 0,
            },
        ]
        worker = SourceAlertWorker(
            store=store,
            fetcher=lambda source: {"USDINR": rows},
            sources=("forex",),
            badge_resolver=lambda source: "DELAYED",
        )
        assert worker.step(now=pd.Timestamp("2026-11-30 09:20", tz="Asia/Kolkata")) == 1
        assert store.recent()[0]["badge"] == "DELAYED"


class TestWiring:
    def test_chart_service_offers_the_four_pairs_and_the_dynamic_notice(self) -> None:
        source = _source()
        service = ChartService(settings_provider=lambda: None, sources={"forex": source})
        assert service.resolve_source("forex") is source
        payload = service.symbols_payload("forex")
        assert payload["source"] == "forex"
        assert [info["symbol"] for info in payload["symbols"]] == [
            "USDINR",
            "EURINR",
            "JPYINR",
            "GBPINR",
        ]
        assert service.source_info("forex").badge == "DELAYED"

    def test_the_context_routes_forex_alerts_and_symbols(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_ALERTS_ALERT_SOURCES=forex\n", encoding="utf-8")
        context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
        assert context.source_alert_worker is not None
        assert context.source_alert_worker.sources == ("forex",)
        assert context._source_symbols("forex") == ("USDINR", "EURINR", "JPYINR", "GBPINR")
        assert context._alert_badge("forex") == "DELAYED"

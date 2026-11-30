"""Phase 2: the optional Upstox ``nse_live`` source and its delayed fallback.

No test here touches the network. The adapter takes an injected ``http_get`` and
the token tests use plain mappings, so the suite never needs an Upstox account.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from kite_alerts.config.settings import Settings
from kite_alerts.ui.app import build_context
from kite_alerts.ui.chart.resilience import ProviderCache
from kite_alerts.ui.chart.symbols import (
    DEFAULT_NSE_SYMBOLS,
    UPSTOX_ETF_SYMBOLS,
    UPSTOX_INSTRUMENTS,
    active_mcx_month,
    resolve_upstox_symbol,
    upstox_mcx_key,
    upstox_symbols,
)
from kite_alerts.ui.chart.types import SourceError
from kite_alerts.ui.chart.upstox_source import (
    BAD_EXPIRY_MESSAGE,
    EXPIRED_TOKEN_MESSAGE,
    MISSING_TOKEN_MESSAGE,
    TokenBucket,
    UpstoxSource,
    upstox_connection_state,
)
from kite_alerts.ui.multi_source_alerts import SOURCE_PROFILES


class _Response:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


def _rows(*, newest_first: bool = True) -> list[list[object]]:
    """Two 1-minute candles in Upstox's documented ISO-8601 shape."""
    rows = [
        ["2026-11-30T09:15:00+05:30", 100.0, 101.0, 99.0, 100.5, 1000, 0],
        ["2026-11-30T09:16:00+05:30", 100.5, 102.0, 100.0, 101.5, 1100, 50],
    ]
    return list(reversed(rows)) if newest_first else rows


def _source(**kwargs: Any) -> UpstoxSource:
    defaults: dict[str, Any] = {
        "environ": {"UPSTOX_ACCESS_TOKEN": "test-token"},
        "now": lambda: 1_796_000_000.0,
        "cache": ProviderCache(ttl=1000.0, clock=lambda: 0.0, jitter=lambda: 0.0),
    }
    defaults.update(kwargs)
    return UpstoxSource(**defaults)


def _settings(tmp_path: Path, *, token: str = "", expiry: str = "") -> Settings:
    return Settings(
        symbols=("NSE:RELIANCE",),
        db_path=tmp_path / "alerts.db",
        upstox_access_token=SecretStr(token),
        upstox_token_expiry=expiry,
    )


class TestConnectionState:
    def test_missing_token_is_unavailable_with_a_plain_message(self) -> None:
        available, reason = upstox_connection_state({})
        assert available is False
        assert reason == MISSING_TOKEN_MESSAGE

    def test_token_without_expiry_is_accepted(self) -> None:
        available, reason = upstox_connection_state({"UPSTOX_ACCESS_TOKEN": "tok"})
        assert available is True
        assert reason == ""

    def test_expired_token_is_unavailable(self) -> None:
        available, reason = upstox_connection_state(
            {
                "UPSTOX_ACCESS_TOKEN": "tok",
                "UPSTOX_TOKEN_EXPIRY": "2026-11-29T06:00:00+05:30",
            },
            now=1_796_000_000.0,
        )
        assert available is False
        assert reason == EXPIRED_TOKEN_MESSAGE

    def test_future_expiry_is_accepted(self) -> None:
        available, _ = upstox_connection_state(
            {
                "UPSTOX_ACCESS_TOKEN": "tok",
                "UPSTOX_TOKEN_EXPIRY": "2026-12-01T06:00:00+05:30",
            },
            now=1_796_000_000.0,
        )
        assert available is True

    def test_bad_expiry_produces_a_distinct_message(self) -> None:
        available, reason = upstox_connection_state(
            {"UPSTOX_ACCESS_TOKEN": "tok", "UPSTOX_TOKEN_EXPIRY": "not-a-date"}
        )
        assert available is False
        assert reason == BAD_EXPIRY_MESSAGE


class TestAvailability:
    def test_settings_are_preferred_over_process_environment(self) -> None:
        settings = SimpleNamespace(
            upstox_access_token=SecretStr("from-settings"),
            upstox_token_expiry="2099-01-01T00:00:00+00:00",
        )
        source = _source(
            environ={"UPSTOX_ACCESS_TOKEN": ""},
            settings_provider=lambda: settings,
        )
        assert source.is_available() is True
        assert source.badge == "LIVE"

    def test_badge_and_notice_follow_the_token_state(self) -> None:
        live = _source()
        assert live.badge == "LIVE"
        assert "Upstox" in live.notice

        missing = _source(environ={})
        assert missing.badge == "DELAYED"
        assert missing.notice == MISSING_TOKEN_MESSAGE
        assert missing.is_available() is False

    def test_enabled_is_always_true_so_the_source_stays_selectable(self) -> None:
        assert _source(environ={}).enabled is True

    def test_fetch_refuses_without_a_token(self) -> None:
        source = _source(environ={}, http_get=lambda *a, **k: pytest.fail("no call"))
        with pytest.raises(SourceError) as caught:
            source.fetch("NSE:RELIANCE", 1, None)
        assert getattr(caught.value, "code", "") == "token_unavailable"


class TestFetch:
    def test_parses_iso_timestamps_and_sorts_oldest_first(self) -> None:
        source = _source(
            http_get=lambda *a, **k: _Response({"status": "success", "data": {"candles": _rows()}})
        )
        result = source.fetch("NSE:RELIANCE", 1, None)
        assert len(result.candles) == 2
        assert result.candles[0].time < result.candles[-1].time
        assert result.candles[-1].close == 101.5
        assert result.candles[-1].oi == 50

    def test_accepts_the_plain_data_list_shape(self) -> None:
        source = _source(http_get=lambda *a, **k: _Response({"status": "success", "data": _rows()}))
        assert len(source.fetch("NSE:RELIANCE", 1, None).candles) == 2

    def test_accepts_numeric_seconds_and_milliseconds(self) -> None:
        seconds = [[1_796_000_000, 100, 101, 99, 100, 10, 0]]
        millis = [[1_796_000_000_000, 100, 101, 99, 100, 10, 0]]
        for rows in (seconds, millis):
            source = _source(http_get=lambda *a, _r=rows, **k: _Response({"data": {"candles": _r}}))
            assert source.fetch("NSE:RELIANCE", 1, None).candles[0].time == 1_796_000_000

    def test_resamples_1_minute_candles_for_the_smaller_charts(self) -> None:
        rows = [
            [
                f"2026-11-30T09:{minute:02d}:00+05:30",
                100 + minute,
                101 + minute,
                99 + minute,
                100 + minute,
                10,
                0,
            ]
            for minute in range(15, 21)
        ]
        source = _source(
            http_get=lambda *a, **k: _Response({"data": {"candles": list(reversed(rows))}})
        )
        for interval in (3, 5, 15):
            result = source.fetch("NSE:RELIANCE", interval, None)
            assert result.candles, interval

    def test_rejected_token_surfaces_a_plain_message(self) -> None:
        for status in (401, 403):
            source = _source(http_get=lambda *a, _s=status, **k: _Response({}, status_code=_s))
            with pytest.raises(SourceError) as caught:
                source.fetch("NSE:RELIANCE", 1, None)
            assert getattr(caught.value, "code", "") == "token_rejected"

    def test_rate_limited_status_has_retry_after(self) -> None:
        source = _source(http_get=lambda *a, **k: _Response({}, status_code=429))
        with pytest.raises(SourceError) as caught:
            source.fetch("NSE:RELIANCE", 1, None)
        assert getattr(caught.value, "code", "") == "rate_limited"
        assert getattr(caught.value, "retry_after", 0) > 0

    def test_token_bucket_refuses_a_burst(self) -> None:
        bucket = TokenBucket(rate=10.0, capacity=0.0, clock=lambda: 0.0)
        source = _source(bucket=bucket, http_get=lambda *a, **k: pytest.fail("no call"))
        with pytest.raises(SourceError) as caught:
            source.fetch("NSE:RELIANCE", 1, None)
        assert getattr(caught.value, "code", "") == "rate_limited"

    def test_unknown_symbol_is_rejected_before_any_request(self) -> None:
        source = _source(http_get=lambda *a, **k: pytest.fail("no call"))
        with pytest.raises(SourceError) as caught:
            source.fetch("NSE:NOTLISTED", 1, None)
        assert getattr(caught.value, "code", "") == "unsupported_symbol"

    def test_error_payload_does_not_leak_provider_body(self) -> None:
        source = _source(http_get=lambda *a, **k: _Response({"status": "error", "data": {}}))
        with pytest.raises(SourceError) as caught:
            source.fetch("NSE:RELIANCE", 1, None)
        assert '{"status"' not in str(caught.value)


class TestSymbols:
    def test_listed_equities_indices_and_etfs_have_keys(self) -> None:
        for symbol in DEFAULT_NSE_SYMBOLS:
            assert resolve_upstox_symbol(symbol).supported, symbol
        for symbol in UPSTOX_ETF_SYMBOLS:
            assert resolve_upstox_symbol(symbol).provider_symbol.startswith("NSE_EQ|")

    def test_unknown_symbols_are_unsupported_with_a_reason(self) -> None:
        info = resolve_upstox_symbol("NSE:NOTLISTED")
        assert info.supported is False
        assert "Upstox instrument key" in info.reason

    def test_mcx_key_uses_the_next_month_and_rolls_over_in_december(self) -> None:
        assert active_mcx_month(date(2026, 11, 30)) == (2026, 12)
        assert upstox_mcx_key("GOLD", date(2026, 11, 30)) == "MCX_FO|GOLD26DECFUT"
        assert active_mcx_month(date(2026, 12, 15)) == (2027, 1)
        assert upstox_mcx_key("SILVER", date(2026, 12, 15)) == "MCX_FO|SILVER27JANFUT"

    def test_symbol_list_covers_configured_etfs_and_mcx(self) -> None:
        symbols = {info.symbol for info in upstox_symbols(("NSE:RELIANCE",))}
        assert "NSE:RELIANCE" in symbols
        assert set(UPSTOX_ETF_SYMBOLS) <= symbols
        assert {"GOLD", "SILVER", "CRUDEOIL"} <= symbols


class TestProfileAndFallback:
    def test_live_profile_uses_nse_rules_and_min_agree_three(self) -> None:
        profile = SOURCE_PROFILES["nse_live"]
        assert profile.badge == "LIVE"
        assert set(profile.rule_ids) == {"ema_cross", "rsi_zone", "macd", "orb", "oi"}
        assert profile.min_agree == 3

    def test_source_info_reports_delayed_when_the_token_is_missing(self) -> None:
        from kite_alerts.ui.chart.service import ChartService

        service = ChartService(
            settings_provider=lambda: None,
            sources={"nse_live": _source(environ={}), "nse_delayed": _source(environ={})},
        )
        info = service.source_info("nse_live")
        assert info.available is False
        assert info.badge == "DELAYED"

    def test_resolve_source_falls_back_to_delayed_when_unavailable(self) -> None:
        from kite_alerts.ui.chart.service import ChartService
        from kite_alerts.ui.chart.sources import DelayedNSESource

        delayed = DelayedNSESource()
        service = ChartService(
            settings_provider=lambda: None,
            sources={"nse_live": _source(environ={}), "nse_delayed": delayed},
        )
        assert service.resolve_source("nse_live") is delayed

    def test_symbols_fall_back_with_the_same_source(self, tmp_path: Path) -> None:
        from kite_alerts.ui.chart.service import ChartService
        from kite_alerts.ui.chart.sources import DelayedNSESource

        service = ChartService(
            settings_provider=lambda: None,
            sources={"nse_live": _source(environ={}), "nse_delayed": DelayedNSESource()},
            watchlist_path=tmp_path / "watchlist.json",
        )
        payload = service.symbols_payload("nse_live")
        assert payload["source"] == "nse_delayed"
        assert payload["badge"] == "DELAYED"

    def test_resolve_alert_source_falls_back_when_the_token_is_missing(
        self, tmp_path: Path
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        assert context.resolve_alert_source("nse_live") == "nse_delayed"

    def test_settings_loaded_from_env_file_enable_the_live_source(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text(
            "UPSTOX_ACCESS_TOKEN=fake-token\nUPSTOX_TOKEN_EXPIRY=2099-01-01T00:00:00+00:00\n",
            encoding="utf-8",
        )
        context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
        live = context.chart.sources["nse_live"]
        assert live.is_available() is True
        assert context.resolve_alert_source("nse_live") == "nse_live"

    def test_configured_reliance_key_is_the_documented_isin(self) -> None:
        assert UPSTOX_INSTRUMENTS["NSE:RELIANCE"] == "NSE_EQ|INE002A01030"

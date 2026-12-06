"""Known-value tests for the pure chart maths."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from kite_alerts.config.settings import StrategyParams
from kite_alerts.core.clock import IST
from kite_alerts.indicators import ema, macd, rsi
from kite_alerts.ui.chart.service import indicator_frame
from kite_alerts.ui.chart.symbols import (
    NSE_INDEX_MAP,
    delayed_symbols,
    resolve_nse_symbol,
)
from kite_alerts.ui.chart.transforms import (
    age_text,
    change_percent,
    change_percent_detail,
    filter_candle_sanity,
    from_frame,
    heikin_ashi,
    ist_label,
    resample_candles,
    to_frame,
)
from kite_alerts.ui.chart.types import Candle
from unit.ui_support_c3 import make_candles, make_frame


def _candle(
    day: int,
    hour: int,
    minute: int,
    close: float,
    *,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
) -> Candle:
    """One 5-minute IST candle with sane OHLC unless overridden."""
    stamp = dt.datetime(2026, 11, day, hour, minute, tzinfo=IST)
    open_value = close if open_ is None else open_
    return Candle(
        time=int(stamp.timestamp()),
        open=open_value,
        high=close + 1.0 if high is None else high,
        low=close - 1.0 if low is None else low,
        close=close,
        volume=1000.0,
    )


class TestTimeAndCandles:
    def test_true_epoch_round_trip_in_ist(self) -> None:
        stamp = pd.Timestamp("2026-11-16 09:15", tz=IST)
        frame = pd.DataFrame(
            {"open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5], "volume": [10]},
            index=pd.DatetimeIndex([stamp]),
        )
        candles = from_frame(frame)
        assert candles[0].time == int(stamp.timestamp())
        assert ist_label(candles[0].time) == "2026-11-16 09:15"
        restored = to_frame(candles)
        assert restored.index[0] == stamp

    def test_age_text_is_plain_language(self) -> None:
        assert age_text(0) == "less than a minute old"
        assert age_text(120) == "2 min old"
        assert age_text(7200) == "2 h old"
        assert age_text(2 * 86400) == "2 d old"


class TestResampling:
    def test_three_minute_buckets_use_ohlcv_rules(self) -> None:
        candles = (
            Candle(1_699_999_920, 100, 102, 99, 101, 10),
            Candle(1_699_999_980, 101, 104, 100, 103, 20),
            Candle(1_700_000_040, 103, 105, 102, 104, 30),
            Candle(1_700_000_100, 104, 106, 103, 105, 40),
        )
        result = resample_candles(candles, 3)
        assert len(result) == 2
        first = result[0]
        assert (first.open, first.high, first.low, first.close, first.volume) == (
            100,
            105,
            99,
            104,
            60,
        )
        second = result[1]
        assert (second.open, second.high, second.low, second.close, second.volume) == (
            104,
            106,
            103,
            105,
            40,
        )

    def test_partial_last_bucket_is_kept(self) -> None:
        candles = make_candles(periods=120)
        result = resample_candles(candles, 15)
        assert len(result) == 8
        assert result[-1].time == candles[-1].time - candles[-1].time % (15 * 60)


class TestHeikinAshi:
    def test_first_two_known_values(self) -> None:
        candles = (
            Candle(0, 100, 110, 90, 105),
            Candle(60, 105, 115, 100, 110),
        )
        result = heikin_ashi(candles)
        first = result[0]
        assert first["open"] == pytest.approx(102.5)
        assert first["close"] == pytest.approx(101.25)
        assert first["high"] == pytest.approx(110)
        assert first["low"] == pytest.approx(90)
        second = result[1]
        assert second["open"] == pytest.approx((102.5 + 101.25) / 2)
        assert second["close"] == pytest.approx(107.5)
        assert second["high"] == pytest.approx(115)
        assert second["low"] == pytest.approx(100)

    def test_empty_series(self) -> None:
        assert heikin_ashi(()) == ()


class TestSymbolMapping:
    def test_nse_equity_and_indices(self) -> None:
        assert resolve_nse_symbol("NSE:RELIANCE").provider_symbol == "RELIANCE.NS"
        assert resolve_nse_symbol("nse:reliance").provider_symbol == "RELIANCE.NS"
        assert resolve_nse_symbol("NSE:NIFTY 50").provider_symbol == "^NSEI"
        assert resolve_nse_symbol("NSE:BANK NIFTY").provider_symbol == "^NSEBANK"
        assert resolve_nse_symbol("NSE:NIFTY").provider_symbol == "^NSEI"

    def test_mapping_table_is_explicit(self) -> None:
        assert NSE_INDEX_MAP["NSE:BANK NIFTY"] == ("^NSEBANK", "BANK NIFTY")

    def test_nfo_is_refused_with_a_reason(self) -> None:
        info = resolve_nse_symbol("NFO:NIFTY26NOVFUT")
        assert info.supported is False
        assert "NFO" in info.reason
        assert "not available" in info.reason

    def test_non_nse_is_refused(self) -> None:
        info = resolve_nse_symbol("NASDAQ:AAPL")
        assert info.supported is False
        assert "NSE" in info.reason

    def test_plain_crypto_tickers_are_valid_but_urls_are_not(self) -> None:
        from kite_alerts.ui.chart.symbols import is_safe_symbol

        assert is_safe_symbol("BTC")
        assert is_safe_symbol("ETH")
        assert is_safe_symbol("NSE:RELIANCE")
        assert not is_safe_symbol("http://evil.example")
        assert not is_safe_symbol("../secret")

    def test_delayed_symbols_keep_order_and_drop_duplicates(self) -> None:
        result = delayed_symbols(("NSE:TEST", "NSE:TEST", "NSE:NIFTY 50", "NFO:FUT"))
        assert [info.symbol for info in result] == ["NSE:TEST", "NSE:NIFTY 50", "NFO:FUT"]
        assert result[-1].supported is False


class TestIndicatorParity:
    def test_chart_indicators_match_the_bot_functions(self) -> None:
        frame = make_frame()
        params = StrategyParams()
        result = indicator_frame(frame, params)
        pd.testing.assert_series_equal(
            result["ema_fast"],
            ema(frame["close"], params.ema_fast, seed=params.indicator_seed),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            result["ema_slow"],
            ema(frame["close"], params.ema_slow, seed=params.indicator_seed),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            result["rsi"],
            rsi(frame["close"], params.rsi_period, seed=params.indicator_seed),
            check_names=False,
        )
        line, signal, histogram = macd(
            frame["close"],
            params.macd_fast,
            params.macd_slow,
            params.macd_signal,
            seed=params.indicator_seed,
        )
        pd.testing.assert_series_equal(result["macd"], line, check_names=False)
        pd.testing.assert_series_equal(result["macd_signal"], signal, check_names=False)
        pd.testing.assert_series_equal(result["macd_hist"], histogram, check_names=False)


class TestChangePercent:
    def test_uses_previous_session_close_not_first_close(self) -> None:
        """The NIFTY +411% case: a low first print must not be the base."""
        previous = tuple(_candle(16, 15, 25 + index, 25_600.0 + index) for index in range(3))
        latest = (
            # A bad first print (the old base) followed by normal prices.
            _candle(17, 9, 15, 5_000.0, open_=5_000.0),
            _candle(17, 9, 20, 25_600.0),
            _candle(17, 9, 25, 25_610.0),
        )
        assert change_percent(previous + latest) == pytest.approx(
            (25_610.0 - (25_600.0 + 2)) / (25_600.0 + 2) * 100
        )

    def test_supplied_previous_close_is_used(self) -> None:
        candles = (_candle(17, 9, 15, 110.0, open_=100.0),)
        assert change_percent(candles, previous_close=100.0) == pytest.approx(10.0)
        assert change_percent_detail(candles, previous_close=100.0).approx is False

    def test_single_session_falls_back_to_session_open(self) -> None:
        candles = (
            _candle(17, 9, 15, 100.0, open_=100.0),
            _candle(17, 9, 20, 105.0),
        )
        detail = change_percent_detail(candles)
        assert detail.value == pytest.approx(5.0)
        assert detail.approx is True

    def test_weekend_uses_friday_close(self) -> None:
        friday = (_candle(13, 15, 25, 200.0), _candle(13, 15, 30, 202.0))
        monday = (_candle(16, 9, 15, 210.0), _candle(16, 9, 20, 212.0))
        assert change_percent(friday + monday) == pytest.approx((212.0 - 202.0) / 202.0 * 100)

    def test_no_candles_returns_none(self) -> None:
        assert change_percent(()) is None
        assert change_percent_detail(()).value is None


class TestCandleSanity:
    def test_drops_non_positive_and_high_below_low(self) -> None:
        candles = (
            _candle(17, 9, 15, 100.0),
            _candle(17, 9, 20, 0.0),
            _candle(17, 9, 25, 101.0, high=99.0, low=102.0),
            _candle(17, 9, 30, 102.0),
        )
        kept, dropped = filter_candle_sanity(candles)
        assert dropped == 2
        assert [candle.close for candle in kept] == [100.0, 102.0]

    def test_drops_single_outlier_close(self) -> None:
        candles = tuple(_candle(17, 9, 15 + index, 25_600.0 + index) for index in range(6))
        poisoned = (
            *candles[:3],
            _candle(17, 9, 33, 5_000.0),
            *candles[3:],
        )
        kept, dropped = filter_candle_sanity(poisoned)
        assert dropped == 1
        assert 5_000.0 not in [candle.close for candle in kept]

    def test_keeps_legitimate_gap_up(self) -> None:
        candles = (
            *(_candle(17, 9, 15 + index, 100.0) for index in range(4)),
            *(_candle(17, 9, 40 + index, 105.0) for index in range(4)),
        )
        kept, dropped = filter_candle_sanity(candles)
        assert dropped == 0
        assert len(kept) == len(candles)

    def test_keeps_twenty_percent_circuit_move(self) -> None:
        candles = (
            *(_candle(17, 9, 15 + index, 100.0) for index in range(4)),
            *(_candle(17, 9, 40 + index, 120.0) for index in range(4)),
        )
        kept, dropped = filter_candle_sanity(candles)
        assert dropped == 0
        assert len(kept) == len(candles)

    def test_single_session_and_short_series_are_safe(self) -> None:
        assert filter_candle_sanity(()) == ((), 0)
        one = (_candle(17, 9, 15, 100.0),)
        assert filter_candle_sanity(one) == (one, 0)

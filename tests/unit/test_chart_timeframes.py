"""Chart timeframes: intraday bar sizes plus long-history zoom levels."""

from __future__ import annotations

from pathlib import Path

import pytest

from kite_alerts.ui.chart.sources import TIMEFRAMES, resolve_timeframe
from kite_alerts.ui.chart.transforms import resample_bars

CODES = ("1m", "3m", "5m", "15m", "30m", "1D", "7D", "30D", "1Y", "5Y", "10Y", "MAX")


class TestTimeframeRegistry:
    @pytest.mark.parametrize("code", CODES)
    def test_all_requested_timeframes_exist(self, code: str) -> None:
        assert code in TIMEFRAMES
        tf = resolve_timeframe(code)
        assert tf.code == code
        assert tf.bar_minutes > 0
        assert tf.period

    def test_all_alias_maps_to_max(self) -> None:
        tf = resolve_timeframe("ALL")
        assert tf.code == "ALL"  # ALIAS is its own entry with same params as MAX
        assert tf.bar_minutes == 43200

    def test_long_history_uses_native_daily_or_weekly_bars(self) -> None:
        assert resolve_timeframe("1Y").provider_interval == "1d"
        assert resolve_timeframe("5Y").provider_interval == "1wk"
        assert resolve_timeframe("MAX").provider_interval == "1mo"
        assert resolve_timeframe("MAX").period == "max"

    def test_intraday_zoom_levels(self) -> None:
        assert resolve_timeframe("1D").bar_minutes == 5
        assert resolve_timeframe("7D").bar_minutes == 30
        assert resolve_timeframe("30D").bar_minutes == 1440

    def test_legacy_integer_intervals_still_resolve(self) -> None:
        for number, code in ((1, "1m"), (3, "3m"), (5, "5m"), (15, "15m")):
            assert resolve_timeframe(number).code == code

    def test_unknown_code_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            resolve_timeframe("999Y")


class TestDailyResampling:
    def test_resample_bars_groups_into_days(self) -> None:
        from kite_alerts.ui.chart.transforms import Candle

        candles = tuple(
            Candle(
                time=float(i * 3600),  # hourly bars
                open=100.0 + i,
                high=101.0 + i,
                low=99.0 + i,
                close=100.5 + i,
                volume=10.0,
            )
            for i in range(48)
        )
        daily = resample_bars(candles, "1D")
        # Epoch 0 is 05:30 IST, so the first IST day bucket is partial -> 3 days.
        assert len(daily) == 3
        assert daily[0].high == max(c.high for c in candles[:19])


class TestTimeframeUI:
    def test_dropdown_has_all_labels(self) -> None:
        static = Path(__import__("kite_alerts").__file__).parent / "ui" / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        block = html.split('id="chart-interval"', 1)[1].split("</select>", 1)[0]
        for label in (
            "1 min",
            "5 min",
            "15 min",
            "30 min",
            "1 day",
            "7 days",
            "30 days",
            "1 year",
            "5 year",
            "10 year",
            "lifetime",
        ):
            assert label in block

"""Reference-value tests for the shared ATR and ADX maths."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from kite_alerts.indicators import adx, atr, true_range


def _frame() -> tuple[pd.Series, pd.Series, pd.Series]:
    highs = pd.Series([2.0, 4.0, 6.0])
    lows = pd.Series([0.0, 1.0, 2.0])
    closes = pd.Series([1.0, 3.0, 5.0])
    return highs, lows, closes


class TestTrueRange:
    def test_uses_the_largest_of_the_three_ranges(self) -> None:
        highs, lows, closes = _frame()
        assert true_range(highs, lows, closes).tolist() == [2.0, 3.0, 4.0]


class TestATR:
    def test_known_value(self) -> None:
        highs, lows, closes = _frame()
        assert atr(highs, lows, closes) == pytest.approx(2.209183673469388)

    def test_two_bar_flat_series(self) -> None:
        highs = pd.Series([101.0, 102.0])
        lows = pd.Series([99.0, 100.0])
        closes = pd.Series([100.0, 101.0])
        assert atr(highs, lows, closes) == pytest.approx(2.0)

    def test_empty_series_is_nan(self) -> None:
        empty = pd.Series([], dtype=float)
        assert math.isnan(atr(empty, empty, empty))


class TestADX:
    def test_steady_uptrend_is_one_hundred(self) -> None:
        highs, lows, closes = _frame()
        assert adx(highs, lows, closes) == pytest.approx(100.0)

    def test_flat_series_has_no_directional_index(self) -> None:
        flat = pd.Series([100.0, 100.0, 100.0, 100.0])
        assert math.isnan(adx(flat + 1, flat - 1, flat))

    def test_empty_series_is_nan(self) -> None:
        empty = pd.Series([], dtype=float)
        assert math.isnan(adx(empty, empty, empty))

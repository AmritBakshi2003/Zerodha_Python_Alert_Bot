"""True range and Average True Range, shared by the engine and the chart."""

from __future__ import annotations

import pandas as pd


def true_range(highs: pd.Series, lows: pd.Series, closes: pd.Series) -> pd.Series:
    """Wilder's true range for aligned high/low/close series."""
    high_low = highs - lows
    high_close = (highs - closes.shift(1)).abs()
    low_close = (lows - closes.shift(1)).abs()
    return pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)


def atr(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    period: int = 14,
) -> float:
    """The latest Average True Range value (Wilder smoothing, ``NaN`` if empty)."""
    if len(closes) == 0:
        return float("nan")
    ranges = true_range(highs, lows, closes)
    return float(ranges.ewm(alpha=1.0 / period, adjust=False).mean().iloc[-1])

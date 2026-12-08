"""Average Directional Index, shared by the engine and the chart."""

from __future__ import annotations

import pandas as pd

from .atr import true_range


def adx(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    period: int = 14,
) -> float:
    """The latest ADX value (0-100), or ``NaN`` when there is no usable data."""
    if len(closes) == 0:
        return float("nan")
    up = highs.diff()
    down = lows.diff()
    plus_dm = up.where((up > down.abs()) & (up > 0), 0.0)
    minus_dm = down.abs().where((down.abs() > up) & (down < 0), 0.0)
    ranges = true_range(highs, lows, closes)
    smoothed = ranges.ewm(alpha=1.0 / period, adjust=False).mean()
    plus_di = 100 * (plus_dm.ewm(alpha=1.0 / period, adjust=False).mean() / smoothed)
    minus_di = 100 * (minus_dm.ewm(alpha=1.0 / period, adjust=False).mean() / smoothed)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
    return float(dx.ewm(alpha=1.0 / period, adjust=False).mean().iloc[-1])

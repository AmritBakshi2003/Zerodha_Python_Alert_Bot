"""Crypto model signal profile — advisory, display-only, no trading endpoints.

Uses a NeuralForecast-style directional adapter on public OHLC candles. ccxt is
referenced only as a public market-data concept; no exchange account, API key or
order/trading endpoint is used. freqtrade is a strategy reference only.
"""

from __future__ import annotations

import math

import pandas as pd

from ..ui.chart.symbols import crypto_symbols
from ..ui.multi_source_alerts import SOURCE_PROFILES, SourceAlert

SOURCE_ID = "crypto_model"


def forecast_direction(
    frame: pd.DataFrame, *, lookback: int = 10, threshold: float = 0.004
) -> tuple[int, float]:
    """Return (direction, confidence) from the last close vs recent mean."""
    if frame is None or "close" not in frame or len(frame) < max(2, lookback + 1):
        return 0, 0.0
    closes = [float(value) for value in frame["close"].tolist() if math.isfinite(float(value))]
    if len(closes) < lookback + 1:
        return 0, 0.0
    recent = closes[-(lookback + 1) : -1]
    mean = sum(recent) / len(recent)
    if mean <= 0:
        return 0, 0.0
    change = (closes[-1] - mean) / mean
    if change >= threshold:
        return 1, min(1.0, abs(change))
    if change <= -threshold:
        return -1, min(1.0, abs(change))
    return 0, 0.0


def evaluate_crypto(symbol: str, frame: pd.DataFrame) -> SourceAlert | None:
    """Evaluate one closed-candle frame with the crypto model profile."""
    direction, confidence = forecast_direction(frame)
    if direction == 0:
        return None
    from ..core.models import Side

    profile = SOURCE_PROFILES[SOURCE_ID]
    side = Side.BUY if direction > 0 else Side.SELL
    return SourceAlert(
        source_id=SOURCE_ID,
        symbol=symbol,
        side=side,
        ts=pd.Timestamp(frame.index[-1]),
        price=float(frame["close"].iloc[-1]),
        reasons=(
            f"Crypto model forecast: {'upward' if direction > 0 else 'downward'} "
            f"momentum (confidence {confidence:.2f}, {profile.label})",
        ),
        rules_used=("crypto_model_forecast",),
        rules_available=1,
    )


def crypto_targets() -> tuple[str, ...]:
    """Every public crypto pair offered by the showcase (24x7, no calendar)."""
    return tuple(info.symbol for info in crypto_symbols())

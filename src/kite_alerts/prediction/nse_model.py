"""NSE model signal profile — advisory, display-only, no order APIs.

Pipeline: closed-candle frame -> pandas/numpy features -> a small autoregressive
directional forecast (an skforecast-style adapter, with no heavy dependency)
-> labelled alert for every configured NSE symbol.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import pandas as pd

from ..config.settings import Settings
from ..ui.chart.symbols import delayed_symbols
from ..ui.multi_source_alerts import SOURCE_PROFILES, SourceAlert

SOURCE_ID = "nse_model"


def forecast_direction(
    frame: pd.DataFrame, *, lookback: int = 10, threshold: float = 0.002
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


def evaluate_nse(symbol: str, frame: pd.DataFrame) -> SourceAlert | None:
    """Evaluate one closed-candle frame with the NSE model profile."""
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
            f"NSE model forecast: {'upward' if direction > 0 else 'downward'} "
            f"momentum (confidence {confidence:.2f}, {profile.label})",
        ),
        rules_used=("nse_model_forecast",),
        rules_available=1,
    )


def nse_targets(settings: Settings | Mapping[str, Any] | None) -> tuple[str, ...]:
    """Every configured NSE symbol; defaults when nothing is configured."""
    configured: tuple[str, ...] = ()
    if settings is not None:
        raw = getattr(settings, "symbols", None)
        if raw is None and isinstance(settings, Mapping):
            raw = settings.get("symbols")
        configured = tuple(str(item) for item in (raw or ()))
    targets = tuple(item for item in configured if str(item).upper().startswith("NSE:"))
    if targets:
        return targets
    return tuple(info.symbol for info in delayed_symbols(()))

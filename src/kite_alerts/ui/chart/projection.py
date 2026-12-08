"""Tier-0 end-of-day volatility range for the chart page.

This module is deliberately read-only and pure: it receives candles, a calendar
and a clock, and returns a plain dictionary. It never imports the notifier, the
alert store or an order API.

The range is an envelope, not a forecast:

* centre = the latest close (no drift);
* sigma = MAD-robust standard deviation of 5-minute log returns over the last
  10 sessions;
* half-width = ``z * sigma * sqrt(remaining 5-minute bars)`` in log space,
  with ``z = 1.2816`` for the 80% range and ``0.6745`` for the 50% range.

Known limits (stated on the page and in the design doc): no intraday
seasonality, no jump/gap modelling, and the range says nothing about direction.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

import pandas as pd

from ...core.calendar import TradingCalendar
from ...core.clock import IST, to_ist
from ...indicators import adx as adx_value
from ...indicators import atr as atr_value
from ...indicators import ema
from ...prediction.engine import (
    calculate_benchmark_relative_strength,
    classify_market_regime,
    consecutive_loss_circuit_breaker,
)
from .transforms import filter_candle_sanity
from .types import Candle

Z80 = 1.2816
Z50 = 0.6745
BAR_MINUTES = 5
SIGMA_SESSIONS = 10
CALIBRATION_SESSIONS = 30
MIN_CALIBRATION_SESSIONS = 20
OPENING_MINUTES = 15
CHECKPOINTS: tuple[tuple[int, int], ...] = ((11, 0), (13, 30))

TIER0_LABEL = "VOLATILITY RANGE (not a prediction)"
TIER1_LABEL = "MODEL ESTIMATE"
APPROX_NOTICE = "estimate, not advice"


def _session_date(candle: Candle) -> dt.date:
    return dt.datetime.fromtimestamp(candle.time, tz=IST).date()


def group_sessions(candles: Iterable[Candle]) -> dict[dt.date, list[Candle]]:
    """Candles grouped by IST trading date, each list in time order."""
    sessions: dict[dt.date, list[Candle]] = {}
    for candle in sorted(candles, key=lambda item: item.time):
        sessions.setdefault(_session_date(candle), []).append(candle)
    return sessions


def robust_sigma(returns: Sequence[float]) -> float | None:
    """MAD-based standard deviation (1.4826 * median absolute deviation)."""
    usable = [value for value in returns if math.isfinite(value)]
    if len(usable) < 2:
        return None
    centre = median(usable)
    deviation = median(abs(value - centre) for value in usable)
    return 1.4826 * deviation


def _log_returns(candles: Sequence[Candle]) -> list[float]:
    values: list[float] = []
    for previous, current in itertools.pairwise(candles):
        if previous.close > 0 and current.close > 0:
            values.append(math.log(current.close / previous.close))
    return values


def sigma_from_sessions(
    sessions: dict[dt.date, list[Candle]],
    *,
    before: dt.date | None = None,
    last_n: int = SIGMA_SESSIONS,
) -> float | None:
    days = sorted(day for day in sessions if before is None or day < before)
    returns: list[float] = []
    for day in days[-last_n:]:
        returns.extend(_log_returns(sessions[day]))
    return robust_sigma(returns)


def range_for(centre: float, sigma: float, bars: float, z: float) -> dict[str, float]:
    """Price range in log space, so it can never go below zero."""
    half = z * sigma * math.sqrt(max(0.0, bars))
    return {
        "low": round(centre * math.exp(-half), 2),
        "high": round(centre * math.exp(half), 2),
        "half_width_pct": round((math.exp(half) - 1.0) * 100.0, 3),
    }


def remaining_minutes(calendar: TradingCalendar, now: dt.datetime) -> float:
    info = calendar.session_info(now)
    if not info.tradable or not info.closes_at:
        return 0.0
    moment = pd.Timestamp(to_ist(now))
    close = pd.Timestamp(info.closes_at)
    return max(0.0, float((close - moment).total_seconds()) / 60.0)


def _close_at_or_before(candles: Sequence[Candle], moment: dt.datetime) -> Candle | None:
    cutoff = moment.timestamp()
    chosen: Candle | None = None
    for candle in candles:
        if candle.time <= cutoff:
            chosen = candle
    return chosen


def calibration_self_check(
    candles: Sequence[Candle],
    calendar: TradingCalendar,
    *,
    max_sessions: int = CALIBRATION_SESSIONS,
) -> dict[str, Any]:
    """Back-test the 80% range at 11:00 and 13:30 on earlier sessions."""
    sessions = group_sessions(candles)
    days = sorted(sessions)
    if len(days) < 2:
        return {
            "contained": 0,
            "total": 0,
            "target_pct": 80,
            "enough_history": False,
            "text": "not enough history",
        }
    contained = 0
    total = 0
    for day in days[:-1][-max_sessions:]:
        sigma = sigma_from_sessions(sessions, before=day)
        if sigma is None:
            continue
        close = sessions[day][-1].close
        window = calendar.window_for(day)
        for hour, minute in CHECKPOINTS:
            moment = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=IST)
            centre_candle = _close_at_or_before(sessions[day], moment)
            if centre_candle is None:
                continue
            close_moment = dt.datetime.combine(day, window.close_time, tzinfo=IST)
            minutes = max(0.0, (close_moment - moment).total_seconds() / 60.0)
            bands = range_for(centre_candle.close, sigma, minutes / BAR_MINUTES, Z80)
            total += 1
            if bands["low"] <= close <= bands["high"]:
                contained += 1
    enough = len(days) - 1 >= MIN_CALIBRATION_SESSIONS
    if not enough:
        text = "not enough history"
    else:
        text = f"contained the close on {contained} of {total} days (target 80%)"
    return {
        "contained": contained,
        "total": total,
        "target_pct": 80,
        "enough_history": enough,
        "text": text,
    }


def tier1_gate(model_meta: dict[str, Any] | None) -> dict[str, Any]:
    """D4: the exact conditions under which a model estimate may be labelled."""
    if not model_meta:
        return {"allowed": False, "reason": "no trained model metadata"}
    if not model_meta.get("trained_at"):
        return {"allowed": False, "reason": "model metadata has no trained_at"}
    try:
        samples = int(model_meta.get("n_samples", 0))
    except (TypeError, ValueError):
        samples = 0
    if samples < 50:
        return {"allowed": False, "reason": "fewer than 50 graded samples"}
    if not bool(model_meta.get("beats_naive")):
        return {"allowed": False, "reason": "does not beat the naive baselines"}
    placeholders = [str(item) for item in model_meta.get("placeholders", [])]
    if placeholders:
        return {
            "allowed": False,
            "reason": "placeholder model inputs: " + ", ".join(placeholders),
        }
    if not bool(model_meta.get("calibrated")):
        return {"allowed": False, "reason": "confidence is not calibrated"}
    return {"allowed": True, "reason": "all tier-1 conditions met"}


@dataclass(frozen=True, slots=True)
class ProjectionInputs:
    candles: Sequence[Candle]
    calendar: TradingCalendar
    now: dt.datetime
    session_based: bool
    stale: bool = False
    stale_note: str = ""
    benchmark_return: float | None = None
    outcomes: Sequence[int] = ()
    model_meta: dict[str, Any] | None = None


def _guardrails(
    candles: Sequence[Candle],
    *,
    benchmark_return: float | None,
    outcomes: Sequence[int],
    symbol_return: float | None,
) -> dict[str, Any]:
    frame = pd.DataFrame(
        {
            "high": [candle.high for candle in candles],
            "low": [candle.low for candle in candles],
            "close": [candle.close for candle in candles],
        }
    )
    directional = adx_value(frame["high"], frame["low"], frame["close"])
    adx = None if pd.isna(directional) else round(float(directional), 2)
    regime = classify_market_regime(adx if adx is not None else 0.0)
    alpha = None
    if benchmark_return is not None and symbol_return is not None:
        alpha = calculate_benchmark_relative_strength(symbol_return, benchmark_return)
    alignment = None
    if len(candles) >= 60:
        trend = ema(pd.Series([candle.close for candle in candles]), 60)
        latest = float(trend.iloc[-1])
        last = candles[-1].close
        if latest > 0 and last > 0:
            alignment = round((last / latest - 1.0) * 100.0, 3)
    threshold = consecutive_loss_circuit_breaker(list(outcomes), 0.5)
    return {
        "adx": adx,
        "atr": round(float(atr_value(frame["high"], frame["low"], frame["close"])), 4),
        "regime": regime,
        "alpha": alpha,
        "hour_alignment_pct": alignment,
        "loss_breaker_threshold": round(float(threshold), 3),
        "outcomes_used": len(outcomes),
    }


def build_projection(inputs: ProjectionInputs) -> dict[str, Any]:
    clean, dropped = filter_candle_sanity(tuple(inputs.candles))
    now = to_ist(inputs.now)
    sessions = group_sessions(clean)
    info = inputs.calendar.session_info(now)
    model_gate = tier1_gate(inputs.model_meta)
    as_of = now.strftime("%Y-%m-%d %H:%M:%S")
    age = max(0.0, now.timestamp() - clean[-1].time) if clean else None
    payload: dict[str, Any] = {
        "ok": True,
        "tier": TIER0_LABEL,
        "tier_id": "tier0",
        "tier1": model_gate,
        "as_of": as_of,
        "as_of_epoch": round(now.timestamp(), 3),
        "session_close": info.closes_at,
        "data_age_seconds": None if age is None else round(age, 1),
        "sample_size": len(sessions),
        "method": (
            "MAD-robust 5-minute log returns over the last 10 sessions, "
            "scaled by sqrt(remaining bars). No drift and no direction."
        ),
        "notice": APPROX_NOTICE,
        "state": "ok",
        "degraded_reason": "",
        "market": {"state": info.state, "label": info.label},
        "current": round(clean[-1].close, 2) if clean else None,
        "ranges": None,
        "calibration": None,
        "guardrails": None,
        "why": [],
        "data_quality": {
            "dropped": dropped,
            "text": "" if not dropped else f"data quality: {dropped} candles ignored",
        },
    }

    if not inputs.session_based:
        payload["state"] = "unsupported"
        payload["degraded_reason"] = (
            "End-of-day projection applies to NSE sessions only; no range is drawn."
        )
        return payload
    if not info.tradable:
        payload["state"] = "market_closed"
        payload["degraded_reason"] = f"NSE is closed ({info.label}). No live projection is drawn."
        return payload
    if inputs.stale:
        payload["state"] = "stale"
        payload["degraded_reason"] = inputs.stale_note or (
            "The provider is serving stale data; the range is the last known value."
        )

    sigma = sigma_from_sessions(sessions)
    if not clean or sigma is None or len(clean) < 15:
        payload["state"] = "insufficient_data" if payload["state"] == "ok" else payload["state"]
        payload["degraded_reason"] = "Not enough clean 5-minute history yet. No range is drawn."
        return payload

    minutes = remaining_minutes(inputs.calendar, now)
    bars = minutes / BAR_MINUTES
    centre = clean[-1].close
    ranges = {
        "80": range_for(centre, sigma, bars, Z80),
        "50": range_for(centre, sigma, bars, Z50),
        "remaining_minutes": round(minutes, 1),
        "remaining_bars": round(bars, 2),
    }
    payload["ranges"] = ranges
    payload["calibration"] = calibration_self_check(clean, inputs.calendar)

    elapsed = inputs.calendar.session_minutes_elapsed(now)
    symbol_return = None
    if len(sessions) >= 2:
        days = sorted(sessions)
        previous_close = sessions[days[-2]][-1].close
        if previous_close > 0:
            symbol_return = centre / previous_close - 1.0
    guardrails = _guardrails(
        clean,
        benchmark_return=inputs.benchmark_return,
        outcomes=inputs.outcomes,
        symbol_return=symbol_return,
    )
    payload["guardrails"] = guardrails
    payload["why"] = [
        {
            "label": "Current price",
            "value": round(centre, 2),
            "source": "latest clean 5-minute close",
            "placeholder": False,
        },
        {
            "label": "5-minute volatility",
            "value": round(sigma * 100.0, 4),
            "unit": "% per bar (robust sigma)",
            "source": "last 10 sessions",
            "placeholder": False,
        },
        {
            "label": "Remaining session",
            "value": round(minutes, 1),
            "unit": "minutes",
            "source": "trading calendar",
            "placeholder": False,
        },
        {
            "label": "Traded sessions",
            "value": len(sessions),
            "source": "delayed candles",
            "placeholder": False,
        },
        {
            "label": "Trend strength (ADX 14)",
            "value": guardrails["adx"],
            "source": "shared ADX(14)",
            "placeholder": False,
        },
        {
            "label": "Benchmark alpha",
            "value": (
                None
                if guardrails["alpha"] is None
                else round(float(guardrails["alpha"]["alpha"]) * 100.0, 3)
            ),
            "unit": "% vs NIFTY",
            "source": "NIFTY 50 change",
            "placeholder": guardrails["alpha"] is None,
        },
        {
            "label": "1-hour alignment",
            "value": guardrails["hour_alignment_pct"],
            "unit": "% vs 1-hour EMA",
            "source": "shared EMA(60)",
            "placeholder": guardrails["hour_alignment_pct"] is None,
        },
        {
            "label": "News sentiment input",
            "value": 0.5,
            "source": "engine feature 11",
            "placeholder": True,
        },
        {
            "label": "Alert momentum input",
            "value": 0.5,
            "source": "engine feature 12",
            "placeholder": True,
        },
    ]

    if payload["state"] == "ok":
        if elapsed < OPENING_MINUTES:
            payload["state"] = "opening"
            payload["degraded_reason"] = (
                "Data is still forming in the first 15 minutes; the range is wide."
            )
        elif not bool(guardrails["regime"]["allowed"]):
            payload["state"] = "choppy"
            payload["degraded_reason"] = (
                "ADX is below 18 (choppy market), so no directional lean is offered."
            )
        elif (guardrails["alpha"] is not None and not bool(guardrails["alpha"]["passes"])) or (
            guardrails["hour_alignment_pct"] is not None and guardrails["hour_alignment_pct"] < 0
        ):
            payload["state"] = "range_only"
            payload["degraded_reason"] = (
                "Guardrails are mixed, so only the volatility range is shown."
            )
    return payload


__all__ = [
    "APPROX_NOTICE",
    "TIER0_LABEL",
    "ProjectionInputs",
    "build_projection",
    "calibration_self_check",
    "group_sessions",
    "range_for",
    "remaining_minutes",
    "robust_sigma",
    "sigma_from_sessions",
    "tier1_gate",
]

"""Read-only chart orchestration: freshness, indicators, signal meter, watchlist.

Every number the page draws is computed here with the bot's own indicator
functions. This module never imports the engine, the notifier or the alert
store, so no chart request can create an alert.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import inspect
import json
import logging
import math
import os
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from ...config.defaults import RULE_IDS
from ...config.settings import Settings, StrategyParams
from ...core.calendar import TradingCalendar, calendar_from_config
from ...core.clock import IST, SystemClock, to_ist
from ...indicators import ema, macd, opening_range, rsi
from ...news.sentiment import sentiment_of
from ...news.trust import trust_for
from ...prediction.engine import calculate_atr_normalized_target
from ...strategy.evaluator import evaluate
from .insights import build_insights
from .projection import (
    ProjectionInputs,
    build_projection,
)
from .sectors import MIN_RANKED_SECTORS, Sector, SectorBoard, load_sector_config
from .sources import (
    INTERVALS,
    TIMEFRAMES,
    ChartSource,
    Timeframe,
    default_sources,
    resolve_timeframe,
)
from .symbols import crypto_symbols, forex_symbols, is_safe_symbol, resolve_nse_symbol
from .transforms import (
    age_text,
    change_percent_detail,
    filter_candle_sanity,
    heikin_ashi,
    ist_label,
    ist_time_label,
    previous_session_close,
    to_frame,
)
from .types import ChartError, SourceError, SourceInfo, SourceSeries, SymbolInfo

log = logging.getLogger(__name__)

RULE_LABELS: dict[str, str] = {
    "ema_cross": "EMA",
    "rsi_zone": "RSI",
    "macd": "MACD",
    "orb": "ORB",
    "oi": "OI",
}

CHART_TYPES: tuple[str, ...] = (
    "candles",
    "hollow",
    "heikin",
    "bars",
    "line",
    "area",
    "baseline",
)

MAX_CANDLES = 5000
DEFAULT_CANDLES = 300
WATCHLIST_LIMIT = 10


def indicator_frame(frame: pd.DataFrame, params: StrategyParams) -> pd.DataFrame:
    """Indicator columns, using exactly the functions the engine's rules use."""
    result = pd.DataFrame(index=frame.index)
    result["ema_fast"] = ema(frame["close"], params.ema_fast, seed=params.indicator_seed)
    result["ema_slow"] = ema(frame["close"], params.ema_slow, seed=params.indicator_seed)
    result["rsi"] = rsi(frame["close"], params.rsi_period, seed=params.indicator_seed)
    line, signal, histogram = macd(
        frame["close"],
        params.macd_fast,
        params.macd_slow,
        params.macd_signal,
        seed=params.indicator_seed,
    )
    result["macd"] = line
    result["macd_signal"] = signal
    result["macd_hist"] = histogram
    return result


def _safe(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


@dataclass(frozen=True, slots=True)
class SignalMeter:
    summary: str
    side: str
    agree: int
    rules: tuple[dict[str, str], ...]
    label: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "side": self.side,
            "agree": self.agree,
            "rules": [dict(rule) for rule in self.rules],
            "label": self.label,
        }


def build_signal(
    frame: pd.DataFrame,
    params: StrategyParams,
    *,
    source_id: str,
    source_label: str,
    session_based: bool,
    supports_oi: bool,
) -> SignalMeter:
    """A read-only interpretation of the five configured rules."""
    evaluation = evaluate("CHART", frame, params, detail=True)
    votes = {vote.rule_id: vote for vote in evaluation.votes}
    rows: list[dict[str, str]] = []
    for rule_id in RULE_IDS:
        label = RULE_LABELS[rule_id]
        rule_settings = params.rules.get(rule_id)
        rule_enabled = bool(rule_settings.enabled) if rule_settings is not None else False
        if not rule_enabled:
            rows.append(
                {"id": rule_id, "label": label, "status": "unavailable", "state": "Off in settings"}
            )
            continue
        if rule_id == "orb" and not session_based:
            rows.append(
                {
                    "id": rule_id,
                    "label": label,
                    "status": "unavailable",
                    "state": "No NSE session on this source",
                }
            )
            continue
        if rule_id == "oi" and not supports_oi:
            rows.append(
                {
                    "id": rule_id,
                    "label": label,
                    "status": "unavailable",
                    "state": "No OI data from this source",
                }
            )
            continue
        vote = votes.get(rule_id)
        if vote is None:
            rows.append(
                {
                    "id": rule_id,
                    "label": label,
                    "status": "unavailable",
                    "state": "Not enough history yet",
                }
            )
            continue
        status = "bullish" if vote.vote > 0 else "bearish" if vote.vote < 0 else "neutral"
        state = (
            vote.reason
            or {
                "bullish": "Points up",
                "bearish": "Points down",
                "neutral": "No clear signal",
            }[status]
        )
        rows.append({"id": rule_id, "label": label, "status": status, "state": state})

    bullish = sum(1 for row in rows if row["status"] == "bullish")
    bearish = sum(1 for row in rows if row["status"] == "bearish")
    if bullish > bearish:
        side = "bullish"
        agree = bullish
    elif bearish > bullish:
        side = "bearish"
        agree = bearish
    else:
        side = "mixed"
        agree = max(bullish, bearish)

    # Count only rules that can actually vote. A disabled rule or one without
    # data must not inflate the denominator: "3 of 5" would imply five active
    # rules when only two were available.
    available = sum(1 for row in rows if row["status"] != "unavailable") or len(rows)
    if side == "mixed" and agree:
        summary = f"{agree} of {available} agree, the rest are split (no clear side yet)"
    elif side == "mixed":
        summary = "No rule has a clear view yet"
    else:
        waiting = next(
            (row["label"] for row in rows if row["status"] != side),
            "",
        )
        summary = f"{agree} of {available} agree ({side})"
        if waiting:
            summary += f", waiting for {waiting}"
    label = f"Informational, based on {source_label} data. No alerts are sent from this source."
    return SignalMeter(summary=summary, side=side, agree=agree, rules=tuple(rows), label=label)


@dataclass
class ChartService:
    settings_provider: Callable[[], Settings | None]
    sources: dict[str, ChartSource] = field(default_factory=default_sources)
    watchlist_path: Path = Path("data/chart_watchlist.json")
    clock: SystemClock = field(default_factory=SystemClock)
    rate_limit_per_minute: int = 300
    _calls: deque[float] = field(default_factory=deque, init=False)
    #: Re-entrant: add/remove hold it while calling _read_extras/_write_extras.
    _watchlist_lock: threading.RLock = field(
        default_factory=threading.RLock, init=False, repr=False
    )
    _watch_cache: tuple[str, float, dict[str, Any]] | None = field(default=None, init=False)
    _daily_cache: dict[tuple[str, str], tuple[float, float | None]] = field(
        default_factory=dict, init=False
    )
    _sector_boards: dict[str, SectorBoard] = field(default_factory=dict, init=False)
    sectors_config_path: Path | None = None
    _calendar_cache: tuple[tuple[object, ...], TradingCalendar] | None = field(
        default=None, init=False
    )

    def __post_init__(self) -> None:
        """Give sources that need settings (the Upstox token) the same provider."""
        for source in self.sources.values():
            if hasattr(source, "settings_provider") and source.settings_provider is None:
                source.settings_provider = self.settings_provider

    # --------------------------------------------------------------- validation
    def source(self, source_id: str) -> ChartSource:
        source = self.sources.get(str(source_id))
        if source is None:
            raise ChartError(
                "Unknown data source. Choose Delayed NSE, NSE live, Forex, Crypto "
                "showcase, Demo replay or Kite live.",
                status=422,
                code="unknown_source",
            )
        return source

    def _get_nse_source(self) -> ChartSource:
        """Upstox when its token works, otherwise the Yahoo delayed fallback."""
        live = self.sources.get("nse_live")
        if live is not None and bool(getattr(live, "is_available", lambda: False)()):
            return live
        delayed = self.sources.get("nse_delayed")
        if delayed is None:  # pragma: no cover - default_sources always has it
            raise ChartError("No NSE data source is configured.", code="unavailable")
        return delayed

    def resolve_source(self, source_id: str) -> ChartSource:
        """The source that will actually serve a request (``nse_live`` -> fallback)."""
        if str(source_id) == "nse_live":
            return self._get_nse_source()
        return self.source(source_id)

    def source_info(self, source_id: str) -> SourceInfo:
        source = self.source(source_id)
        notice = {
            "nse_live": "Live NSE data via Upstox. Read-only market data, no orders.",
            "nse_delayed": "Unofficial delayed NSE data. Not live.",
            "forex": "Forex spot rates from a free public provider. Read-only, no orders.",
            "crypto_showcase": "Crypto showcase is not NSE data.",
            "demo": "A made-up day for practice. Nothing is saved.",
        }.get(source.id, "")
        if source.id in ("kite_live", "nse_live", "forex"):
            # The source owns the wording so it can never drift from its state.
            notice = str(getattr(source, "notice", "") or notice)
        enabled = source.enabled
        available = enabled
        if source.id == "nse_live":
            available = bool(getattr(source, "is_available", lambda: enabled)())
        return SourceInfo(
            id=source.id,
            label=source.label,
            badge=source.badge,
            available=available,
            enabled=enabled,
            reason="" if available else notice,
            notice=notice,
            supports_oi=source.supports_oi,
        )

    def validate_interval(self, interval: str | int) -> Timeframe:
        """Accept UI timeframe codes and legacy integer minute intervals."""
        try:
            return resolve_timeframe(interval)
        except ValueError:
            raise ChartError(
                "Choose a valid timeframe (1m, 5m, 15m, 30m, 1 day … lifetime)."
            ) from None

    def validate_limit(self, limit: int) -> int:
        try:
            value = int(limit)
        except (TypeError, ValueError):
            raise ChartError("Candle limit must be a number.") from None
        if value < 10 or value > MAX_CANDLES:
            raise ChartError(f"Candle limit must be between 10 and {MAX_CANDLES}.")
        return value

    def _watchlist_key(self, source_id: str) -> str:
        """The store key one named source uses for its watchlist.

        Every source in the picker keeps its own list, even when two sources
        (such as ``nse_live`` and ``nse_delayed``) can serve the same candles.
        The key is the requested source id, not the fallback lane, so adding a
        chart under one source never populates another.
        """
        return str(source_id)

    def _watchlist_info(
        self, source: ChartSource, settings: Settings | None, symbol: str
    ) -> SymbolInfo:
        """Resolve one stored watchlist symbol for its source.

        The NSE lanes accept any syntactically valid NSE ticker. Every other
        source advertises a fixed universe, so an entry is only valid while it
        is still in that universe; a symbol that disappeared from Settings is
        shown as unsupported (and therefore removable) rather than silently
        dropped.
        """
        if source.id in {"nse_live", "nse_delayed"}:
            return resolve_nse_symbol(symbol)
        normalized = str(symbol or "").strip().upper()
        for info in source.symbols(settings):
            if info.symbol == normalized:
                return info
        return SymbolInfo(
            normalized,
            normalized,
            "",
            supported=False,
            reason=f"{source.label} does not offer {normalized}.",
        )

    def _symbols_for(
        self,
        source: ChartSource,
        settings: Settings | None,
        watchlist_key: str | None = None,
    ) -> tuple[SymbolInfo, ...]:
        symbols = list(source.symbols(settings))
        key = self._watchlist_key(watchlist_key or source.id)
        if key in {"nse_live", "nse_delayed"}:
            known = {info.symbol for info in symbols}
            for extra in self._read_extras().get(key, []):
                if extra in known:
                    continue
                known.add(extra)
                symbols.append(resolve_nse_symbol(extra))
        return tuple(symbols)

    def resolve_symbol(
        self, source: ChartSource, symbol: str, settings: Settings | None
    ) -> SymbolInfo:
        requested = str(symbol or "").strip().upper()
        if not requested or not is_safe_symbol(requested):
            raise ChartError(
                "Choose a symbol from the list. Symbols may contain letters, numbers and : . & _ -",
                code="invalid_symbol",
            )
        if source.id == "nse_delayed":
            configured = settings.symbols if settings is not None else ()
            from .symbols import lookup_nse

            info = lookup_nse(configured, requested)
            if not info.supported:
                raise ChartError(info.reason, code="unsupported_symbol")
            return info
        for info in source.symbols(settings):
            if info.symbol == requested:
                return info
        raise ChartError(
            f"{requested} is not available from {source.label}. Choose one of the listed symbols.",
            code="invalid_symbol",
        )

    # ------------------------------------------------------------------- series
    def _series(
        self,
        source: ChartSource,
        symbol: str,
        interval: int,
        settings: Settings | None,
        timeframe: Timeframe | None = None,
    ) -> tuple[SymbolInfo, SourceSeries]:
        info = self.resolve_symbol(source, symbol, settings)
        try:
            # Test doubles and third-party sources may still use the old 3-arg
            # fetch signature; only pass the timeframe when it is accepted.
            accepts_timeframe = "timeframe" in inspect.signature(source.fetch).parameters
            if accepts_timeframe:
                series = source.fetch(info.symbol, interval, settings, timeframe=timeframe)
            else:
                series = source.fetch(info.symbol, interval, settings)
        except SourceError as exc:
            raise ChartError(
                exc.message, status=503, code=exc.code, retry_after=exc.retry_after
            ) from None
        except ChartError:
            raise
        except Exception as exc:
            # A provider bug (or an unexpected library error) must never become
            # a bare 500 on a hosted deployment (H1 / CP6).
            log.warning("chart source %s failed (%s)", source.id, type(exc).__name__)
            raise ChartError(
                f"{source.label} is temporarily unavailable. Try Demo replay.",
                status=503,
                code="source_unavailable",
            ) from None
        if not series.candles:
            raise ChartError(f"No candles are available from {source.label} right now.", status=503)
        return info, series

    def _params(self, settings: Settings | None) -> StrategyParams:
        return settings.params if settings is not None else StrategyParams()

    def _calendar(self, settings: Settings | None) -> TradingCalendar:
        key = self._calendar_key(settings)
        if self._calendar_cache is not None and self._calendar_cache[0] == key:
            return self._calendar_cache[1]
        if settings is None:
            calendar = TradingCalendar()
        else:
            calendar = calendar_from_config(
                open_value=settings.session.open_time,
                close_value=settings.session.close_time,
                holiday_file=settings.session.holiday_file,
                special_sessions_file=settings.session.special_sessions_file,
                pre_open_value=settings.session.pre_open_time,
                closing_value=settings.session.closing_end,
            )
        self._calendar_cache = (key, calendar)
        return calendar

    def _calendar_key(self, settings: Settings | None) -> tuple[object, ...]:
        """Cache by the values that build the calendar, never by ``id(settings)``.

        ``id`` is only unique among live objects: a reloaded ``Settings`` can reuse
        a freed address and silently keep the old session window (F25). Stamping
        the YAML files also means editing ``holidays.yaml`` is picked up without a
        restart.
        """
        if settings is None:
            return ("default",)
        session = settings.session
        return (
            session.open_time,
            session.close_time,
            session.pre_open_time,
            session.closing_end,
            self._file_stamp(session.holiday_file),
            self._file_stamp(session.special_sessions_file),
        )

    @staticmethod
    def _file_stamp(path: Path | None) -> tuple[str, int, int]:
        if path is None:
            return ("", 0, 0)
        try:
            resolved = str(path.expanduser().resolve())
            stat = path.stat()
        except OSError:
            return (str(path), -1, -1)
        return (resolved, stat.st_mtime_ns, stat.st_size)

    def _previous_close(
        self,
        source: ChartSource,
        symbol: str,
        settings: Settings | None,
        *,
        before: dt.date,
    ) -> float | None:
        """Previous session close from the same provider's daily candles.

        Cached for a minute because a ten-symbol watchlist would otherwise ask
        the provider for ten extra daily series on every refresh. Any failure is
        non-fatal: the caller falls back to the session open and marks the value
        approximate.
        """
        key = (source.id, symbol)
        now = time.monotonic()
        cached = self._daily_cache.get(key)
        if cached is not None and now - cached[0] < 60.0:
            return cached[1]
        value: float | None = None
        try:
            timeframe = resolve_timeframe("30D")
            accepts_timeframe = "timeframe" in inspect.signature(source.fetch).parameters
            series = (
                source.fetch(symbol, 1440, settings, timeframe=timeframe)
                if accepts_timeframe
                else source.fetch(symbol, 1440, settings)
            )
            clean, _ = filter_candle_sanity(series.candles)
            value = previous_session_close(clean, before=before)
        except Exception:
            value = None
        self._daily_cache[key] = (now, value)
        return value

    def candles(
        self,
        source_id: str,
        symbol: str,
        interval: str | int = "5m",
        limit: int = DEFAULT_CANDLES,
    ) -> dict[str, Any]:
        source = self.resolve_source(source_id)
        timeframe = self.validate_interval(interval)
        # Long-history bars are served by the delayed provider even when an
        # Upstox token is present; its intraday API has no day/week/month bars.
        if timeframe.bar_minutes >= 1440 and source.id == "nse_live":
            source = self.resolve_source("nse_delayed")
        if not source.enabled:
            disabled = self.source_info(source.id)
            reason = disabled.reason or disabled.notice
            detail = f"{disabled.label} is not available right now."
            if reason:
                detail = f"{detail} {reason}"
            raise ChartError(
                f"{detail} Choose Delayed NSE, Crypto showcase or Demo replay.",
                status=422,
                code="source_disabled",
            )
        limit = self.validate_limit(limit)
        settings = self.settings_provider()
        info, series = self._series(
            source, symbol, timeframe.bar_minutes, settings, timeframe=timeframe
        )
        params = self._params(settings)
        clean_candles, dropped = filter_candle_sanity(series.candles)
        if not clean_candles:
            raise ChartError(
                "Every candle from this source failed the data-quality check. "
                "Try again or pick another symbol.",
                status=503,
                code="invalid_data",
            )

        frame = to_frame(clean_candles)
        indicators = indicator_frame(frame, params)
        combined = pd.concat([frame, indicators], axis=1)
        visible = combined.tail(limit).copy()
        ha_values = {
            int(row["time"]): row
            for row in heikin_ashi(clean_candles[-len(visible) :] if len(visible) else ())
        }

        candles: list[dict[str, Any]] = []
        for ts, row in visible.iterrows():
            epoch = int(ts.timestamp())
            ha = ha_values.get(epoch, {})
            candles.append(
                {
                    "time": epoch,
                    "ist": ist_label(epoch),
                    "open": _safe(row["open"]),
                    "high": _safe(row["high"]),
                    "low": _safe(row["low"]),
                    "close": _safe(row["close"]),
                    "volume": _safe(row["volume"]),
                    "ema_fast": _safe(row["ema_fast"]),
                    "ema_slow": _safe(row["ema_slow"]),
                    "rsi": _safe(row["rsi"]),
                    "macd": _safe(row["macd"]),
                    "macd_signal": _safe(row["macd_signal"]),
                    "macd_hist": _safe(row["macd_hist"]),
                    "oi": _safe(row["oi"]) if "oi" in combined.columns else None,
                    "ha_open": _safe(ha.get("open")),
                    "ha_high": _safe(ha.get("high")),
                    "ha_low": _safe(ha.get("low")),
                    "ha_close": _safe(ha.get("close")),
                }
            )

        now = self.clock.now()
        last_epoch = clean_candles[-1].time
        age_seconds = max(0.0, now.timestamp() - last_epoch)
        market = self.market_clock(now)
        session_based = source.session_based
        supports_oi = bool(series.supports_oi and "oi" in combined.columns)
        orb = None
        if session_based:
            opening = opening_range(
                frame,
                params.orb_minutes,
                session_open=self._calendar(settings).window.open_time,
            )
            if opening is not None:
                orb = {
                    "high": opening.high,
                    "low": opening.low,
                    "start": int(opening.start.timestamp()),
                    "formed_at": int(opening.end.timestamp()),
                    "label": (
                        f"Opening range {opening.start.strftime('%H:%M')}–"
                        f"{opening.end.strftime('%H:%M')}"
                    ),
                }

        signal_frame = combined.tail(max(200, params.max_bars)).copy()
        signal_supports_oi = supports_oi
        if len(signal_frame) < params.warmup_bars and interval != 1:
            # A 15-minute (or short Demo) view can be younger than the indicator
            # warm-up. Read the native 1-minute history for the meter only, so
            # the chart timeframe never changes the meaning of the five rules.
            try:
                native = source.fetch(info.symbol, 1, settings)
                native_clean, _ = filter_candle_sanity(native.candles)
                native_frame = to_frame(native_clean)
                signal_frame = pd.concat(
                    [native_frame, indicator_frame(native_frame, params)], axis=1
                ).tail(max(200, params.max_bars))
                signal_supports_oi = bool(native.supports_oi and "oi" in signal_frame.columns)
            except SourceError:
                pass
        if "oi" not in signal_frame.columns:
            signal_frame["oi"] = float("nan")
        signal = build_signal(
            signal_frame,
            params,
            source_id=source.id,
            source_label=source.label,
            session_based=session_based,
            supports_oi=signal_supports_oi,
        )

        message = series.message
        if not message and source.session_based and not market["is_open"]:
            message = f"NSE is closed ({market['state']}). Showing the latest available candles."
        return {
            "ok": True,
            "source": source.id,
            "source_label": source.label,
            "badge": source.badge,
            "symbol": info.symbol,
            "symbol_label": info.label,
            "interval": interval,
            "provider_interval": series.provider_interval,
            "candles": candles,
            "chart_types": list(CHART_TYPES),
            "orb": orb,
            "oi": {
                "available": supports_oi,
                "message": "" if supports_oi else "No OI data from this source",
            },
            "signal": signal.as_dict(),
            "freshness": {
                "latest_ist": ist_label(last_epoch),
                "latest_time": ist_time_label(last_epoch),
                "age_seconds": round(age_seconds, 1),
                "age_text": age_text(age_seconds),
                "delay_seconds": series.delay_seconds,
                "checked_at": now.strftime("%H:%M:%S"),
                "stale": series.stale,
                "stale_since": (
                    dt.datetime.fromtimestamp(series.stale_since, tz=IST).strftime("%H:%M:%S")
                    if series.stale_since
                    else ""
                ),
                "quality": {
                    "dropped": dropped,
                    "text": f"data quality: {dropped} candles ignored" if dropped else "",
                },
            },
            "market": market,
            "stale": series.stale,
            "retry_after": round(series.retry_after, 1),
            "message": message,
            "notice": self.source_info(source.id).notice,
            # The feed state this payload was rendered from, "" for non-feed
            # sources (N1: the browser can never claim LIVE from stale text).
            "feed_state": getattr(source, "availability_state", ""),
        }

    def live(self, source_id: str, symbol: str, interval: str | int = "1m") -> dict[str, Any]:
        payload = self.candles(source_id, symbol, interval=interval, limit=10)
        payload["candles"] = payload["candles"][-2:]
        return payload

    # ------------------------------------------------------------------- routes
    def symbols_payload(self, source_id: str) -> dict[str, Any]:
        source = self.resolve_source(source_id)
        settings = self.settings_provider()
        return {
            "ok": True,
            "source": source.id,
            "label": source.label,
            "badge": source.badge,
            "enabled": source.enabled,
            "supports_oi": source.supports_oi,
            "interval": 5,
            "intervals": list(INTERVALS),
            "timeframes": [
                {"code": tf.code, "label": tf.label, "bar_minutes": tf.bar_minutes}
                for tf in TIMEFRAMES.values()
            ],
            "chart_types": list(CHART_TYPES),
            "symbols": [
                info.as_dict() for info in self._symbols_for(source, settings, str(source_id))
            ],
            "notice": self.source_info(source.id).notice,
            "feed_state": getattr(source, "availability_state", ""),
        }

    def market_clock(self, now: dt.datetime | None = None) -> dict[str, Any]:
        """The dashboard clock, rendered entirely from ``session_info`` (F4)."""
        settings = self.settings_provider()
        calendar = self._calendar(settings)
        moment = to_ist(now or self.clock.now())
        info = calendar.session_info(moment)

        if info.tradable and info.closes_at:
            target = pd.Timestamp(info.closes_at)
            event = "Closes"
        else:
            target = pd.Timestamp(info.opens_at) if info.opens_at else calendar.next_open(moment)
            event = "Opens"
        seconds = max(0, int((target - moment).total_seconds()))

        payload = info.as_dict()
        payload.update(
            {
                "notice": "" if info.tradable else info.detail,
                "next_event": event,
                "next_event_at": target.strftime("%Y-%m-%d %H:%M"),
                "countdown_seconds": seconds,
                "holiday": calendar.is_holiday(moment.date()),
            }
        )
        return payload

    def holiday_summary(self, today: dt.date | None = None) -> dict[str, Any]:
        """What /api/about shows about the configured calendar (F3)."""
        calendar = self._calendar(self.settings_provider())
        day = today or to_ist(self.clock.now()).date()
        return {
            "count": len(calendar.holiday_dates),
            "source": calendar.source,
            "year": day.year,
            "dates": sorted(d.isoformat() for d in calendar.holiday_dates if d.year == day.year),
            "warnings": calendar.holiday_warnings(day),
            "special_sessions": [
                {
                    "date": session.day.isoformat(),
                    "open": session.open_time.strftime("%H:%M"),
                    "close": session.close_time.strftime("%H:%M"),
                    "label": session.label,
                }
                for session in calendar.configured_special_sessions
            ],
        }

    def clock_payload(self) -> dict[str, Any]:
        return {"ok": True, "market": self.market_clock()}

    # ---------------------------------------------------------------- watchlist
    def _read_extras(self) -> dict[str, list[str]]:
        # Readers share the writer lock: on Windows os.replace fails with
        # "Access is denied" if another thread has the file open (F21).
        with self._watchlist_lock:
            try:
                raw = json.loads(self.watchlist_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return {}
            symbols = raw.get("symbols") if isinstance(raw, dict) else None
            if not isinstance(symbols, dict):
                return {}
            result: dict[str, list[str]] = {}
            for source_id, values in symbols.items():
                if source_id not in self.sources or not isinstance(values, list):
                    continue
                result[source_id] = [
                    str(value).strip().upper()
                    for value in values
                    if isinstance(value, str) and is_safe_symbol(value)
                ][:WATCHLIST_LIMIT]
            return result

    def _write_extras(self, extras: dict[str, list[str]]) -> None:
        path = self.watchlist_path
        path.parent.mkdir(parents=True, exist_ok=True)
        # A per-writer name: two concurrent saves must never write the same temp
        # file (on Windows that is a PermissionError, elsewhere a torn read).
        temp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            temp.write_text(
                json.dumps({"symbols": extras}, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            temp.replace(path)
        finally:
            # A successful replace already removed the temp; on failure do not
            # leave a stray file behind.
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)

    def add_watchlist(self, source_id: str, symbol: str) -> dict[str, Any]:
        source = self.resolve_source(source_id)
        watchlist_key = self._watchlist_key(source_id)
        if source.id == "demo":
            raise ChartError(
                "The demo replay is practice only; it does not save a watchlist.",
                code="fixed_watchlist",
            )
        info = self._watchlist_info(source, self.settings_provider(), symbol)
        if not info.supported:
            raise ChartError(info.reason, code="unsupported_symbol")
        with self._watchlist_lock:
            extras = self._read_extras()
            current = extras.setdefault(watchlist_key, [])
            if info.symbol not in current:
                if len(current) >= WATCHLIST_LIMIT:
                    raise ChartError(
                        f"The watchlist already has {WATCHLIST_LIMIT} added symbols. "
                        "Remove one first."
                    )
                current.append(info.symbol)
                self._write_extras(extras)
            self._watch_cache = None
        return self.watchlist(source_id)

    def remove_watchlist(self, source_id: str, symbol: str) -> dict[str, Any]:
        source = self.resolve_source(source_id)
        watchlist_key = self._watchlist_key(source_id)
        if source.id == "demo":
            raise ChartError("The demo replay has no saved watchlist.", code="fixed_watchlist")
        normalized = str(symbol or "").strip().upper()
        with self._watchlist_lock:
            extras = self._read_extras()
            current = extras.get(watchlist_key, [])
            if normalized not in current:
                raise ChartError(
                    "That symbol is not a user-added watchlist entry.",
                    code="not_removable",
                )
            extras[watchlist_key] = [value for value in current if value != normalized]
            self._write_extras(extras)
            self._watch_cache = None
        return self.watchlist(source_id)

    def projection(
        self,
        source_id: str,
        symbol: str,
        interval: str | int = "5m",
        *,
        outcomes: tuple[int, ...] = (),
    ) -> dict[str, Any]:
        """The Tier-0 end-of-day volatility range for one chart symbol."""
        source = self.resolve_source(source_id)
        timeframe = self.validate_interval(interval)
        settings = self.settings_provider()
        now = self.clock.now()
        calendar = self._calendar(settings)
        if not source.session_based:
            payload = build_projection(
                ProjectionInputs(
                    candles=(),
                    calendar=calendar,
                    now=now,
                    session_based=False,
                )
            )
            payload.update(source=source.id, badge=source.badge)
            return payload
        if not source.enabled:
            disabled = self.source_info(source.id)
            detail = f"{disabled.label} is not available right now."
            if disabled.reason or disabled.notice:
                detail = f"{detail} {disabled.reason or disabled.notice}"
            raise ChartError(detail, status=422, code="source_disabled")

        info, series = self._series(
            source, symbol, timeframe.bar_minutes, settings, timeframe=timeframe
        )
        clean, _ = filter_candle_sanity(series.candles)
        benchmark_return = self._benchmark_return(source, info.symbol, settings)
        payload = build_projection(
            ProjectionInputs(
                candles=clean,
                calendar=calendar,
                now=now,
                session_based=True,
                stale=series.stale,
                stale_note=series.message,
                benchmark_return=benchmark_return,
                outcomes=outcomes,
            )
        )
        payload.update(source=source.id, badge=source.badge)
        return payload

    def _benchmark_return(
        self,
        source: ChartSource,
        symbol: str,
        settings: Settings | None,
    ) -> float | None:
        """Today's NIFTY return as a fraction, or ``None`` when unavailable."""
        if source.id not in ("nse_live", "nse_delayed") or symbol == "NSE:NIFTY 50":
            return None
        try:
            series = source.fetch("NSE:NIFTY 50", 5, settings)
            benchmark, _ = filter_candle_sanity(series.candles)
            change = change_percent_detail(benchmark)
            if change.value is None:
                return None
            return float(change.value) / 100.0
        except Exception:
            return None

    def sectors(
        self,
        source_id: str,
        *,
        news_store: Any = None,
        config_path: Path | None = None,
    ) -> dict[str, Any]:
        """The read-only sector boom board for one NSE source."""
        source = self.resolve_source(source_id)
        if source.id not in ("nse_live", "nse_delayed"):
            raise ChartError(
                "The sector board is available for NSE sources only.",
                status=422,
                code="unsupported_source",
            )
        if not source.enabled:
            disabled = self.source_info(source.id)
            detail = f"{disabled.label} is not available right now."
            if disabled.reason or disabled.notice:
                detail = f"{detail} {disabled.reason or disabled.notice}"
            raise ChartError(detail, status=422, code="source_disabled")
        settings = self.settings_provider()
        board = self._sector_boards.get(source.id)
        if board is None:
            path = config_path or self.sectors_config_path or self._default_sectors_path()
            try:
                config = load_sector_config(path)
            except (OSError, ValueError) as exc:
                return {
                    "ok": False,
                    "source": source.id,
                    "badge": source.badge,
                    "state": "unavailable",
                    "degraded_reason": f"Sector config unavailable: {exc}",
                    "sectors": [],
                    "showcase": self._showcase_tiles(settings),
                    "ranked": False,
                }

            def fetch(symbol: str) -> tuple[Any, ...]:
                series = source.fetch(symbol, 5, settings)
                return tuple(series.candles)

            def news() -> list[dict[str, Any]]:
                if news_store is None:
                    return []
                return list(news_store.recent(limit=100))

            board = SectorBoard(
                config=config,
                fetch=fetch,
                clock=lambda: self.clock.now().timestamp(),
                news_provider=news,
            )
            self._sector_boards[source.id] = board
        payload = board.payload()
        payload.update(
            source=source.id,
            badge=source.badge,
            showcase=self._showcase_tiles(settings),
        )
        return payload

    def sector_boom(
        self,
        source_id: str,
        *,
        region: str = "india",
        limit: int = 50,
        news_store: Any = None,
    ) -> dict[str, Any]:
        """News-driven sector boom board for one NSE source.

        Groups recent news items by sector using ``config/sectors.yaml``
        (matched_tickers → sector), computes a sentiment score per sector from
        headline sentiment, derives a badge via ``trust_for()``, and reports a
        mover count from the watchlist. Read-only and display-only: never an
        alert trigger and never sent to any external channel.
        """
        source = self.resolve_source(source_id)
        if source.id not in ("nse_live", "nse_delayed"):
            raise ChartError(
                "The sector boom board is available for NSE sources only.",
                status=422,
                code="unsupported_source",
            )
        if not source.enabled:
            disabled = self.source_info(source.id)
            detail = f"{disabled.label} is not available right now."
            if disabled.reason or disabled.notice:
                detail = f"{detail} {disabled.reason or disabled.notice}"
            raise ChartError(detail, status=422, code="source_disabled")

        # Load sector config
        config_path = self.sectors_config_path or self._default_sectors_path()
        try:
            config = load_sector_config(config_path)
        except (OSError, ValueError) as exc:
            return {
                "ok": False,
                "source": source.id,
                "badge": source.badge,
                "state": "unavailable",
                "degraded_reason": f"Sector config unavailable: {exc}",
                "sectors": [],
                "ranked": False,
            }

        # Get news items for the region, bounded to the chart clock's month
        now = self.clock.now()
        items = list(news_store.recent(region=region, limit=limit, now=now)) if news_store else []

        # Build symbol → sector mapping
        symbol_to_sector: dict[str, Sector] = {}
        for sector in config.sectors:
            for symbol in sector.symbols:
                symbol_to_sector[symbol] = sector

        # Group news by sector via matched_tickers
        sector_items: dict[str, list[dict[str, Any]]] = {sector.id: [] for sector in config.sectors}
        for item in items:
            for ticker in item.get("matched_tickers", []):
                matched_sector = symbol_to_sector.get(ticker)
                if matched_sector is not None:
                    sector_items[matched_sector.id].append(item)

        # Get watchlist symbols for mover counts
        watchlist_result = self.watchlist(source_id)
        watchlist_symbols = {item["symbol"] for item in watchlist_result.get("items", [])}

        # Build sector rows
        rows: list[dict[str, Any]] = []
        for sector in config.sectors:
            sector_news = sector_items[sector.id]
            if not sector_news:
                continue

            # Sentiment score from headline sentiment (BULLISH=+1, BEARISH=-1, NEUTRAL=0)
            sentiments = [sentiment_of(item.get("title", "")) for item in sector_news]
            bullish = sum(1 for s in sentiments if s == "BULLISH")
            bearish = sum(1 for s in sentiments if s == "BEARISH")
            total = len(sentiments)
            sentiment_score = (bullish - bearish) / total if total else 0.0

            # Badge via trust_for: best (lowest) tier among matching items,
            # corroboration from the number of agreeing items
            tiers = [item.get("tier", 3) for item in sector_news]
            best_tier = min(tiers)
            badge, score = trust_for(best_tier, corroboration=len(sector_news) - 1)

            # Mover count: how many sector symbols are in the watchlist
            mover_count = sum(1 for symbol in sector.symbols if symbol in watchlist_symbols)

            rows.append(
                {
                    "id": sector.id,
                    "name": sector.name,
                    "sentiment_score": round(sentiment_score, 3),
                    "badge": badge,
                    "score": score,
                    "mover_count": mover_count,
                    "news_count": total,
                }
            )

        # Rank by sentiment score descending
        rows.sort(key=lambda r: -r["sentiment_score"])
        for index, row in enumerate(rows, start=1):
            row["rank"] = index

        return {
            "ok": True,
            "source": source.id,
            "badge": source.badge,
            "region": region,
            "ranked": len(rows) >= MIN_RANKED_SECTORS,
            "sectors": rows,
            "notice": "Display-only. News tone is low confidence and never an alert trigger.",
        }

    @staticmethod
    def _default_sectors_path() -> Path:
        return Path(__file__).resolve().parents[4] / "config" / "sectors.yaml"

    def _showcase_tiles(self, settings: Settings | None) -> list[dict[str, Any]]:
        """Crypto/forex are info-only: change only, never scored or ranked."""
        tiles: list[dict[str, Any]] = []
        choices = (
            ("crypto_showcase", crypto_symbols(), "Crypto showcase"),
            ("forex", forex_symbols(), "Forex"),
        )
        for source_id, symbols, label in choices:
            source = self.sources.get(source_id)
            if source is None or not symbols:
                continue
            symbol_info = symbols[0]
            tile: dict[str, Any] = {
                "id": source_id,
                "label": label,
                "symbol": symbol_info.symbol,
                "symbol_label": symbol_info.label,
                "badge": source.badge,
                "state": "info_only",
                "notice": "Change only. Not scored, not ranked, not a NSE sector.",
            }
            try:
                series = source.fetch(symbol_info.symbol, 5, settings)
                clean, _ = filter_candle_sanity(series.candles)
                tile["change_pct"] = change_percent_detail(clean).value
                tile["stale"] = series.stale
            except Exception:
                tile["change_pct"] = None
                tile["stale"] = False
                tile["reason"] = "Not available right now."
            tiles.append(tile)
        return tiles

    def grid_eod(self, source_id: str, interval: str | int = "5m") -> dict[str, Any]:
        """Up to six watchlist cards with today's path and the Tier-0 range."""
        watch = self.watchlist(source_id)
        cards: list[dict[str, Any]] = []
        for item in watch["items"][:6]:
            card: dict[str, Any] = {
                "symbol": item["symbol"],
                "label": item.get("label", item["symbol"]),
                "change_pct": item.get("change_pct"),
                "sparkline": list(item.get("sparkline") or []),
                "current": item.get("last"),
                "state": "unavailable",
                "degraded_reason": item.get("reason", ""),
                "ranges": None,
                "delta_atr_multiple": None,
                "tier": None,
            }
            if not item.get("supported") or item.get("last") is None:
                cards.append(card)
                continue
            try:
                projection = self.projection(source_id, item["symbol"], interval=interval)
            except ChartError as exc:
                card["degraded_reason"] = exc.message
                cards.append(card)
                continue
            ranges = projection.get("ranges")
            guardrails = projection.get("guardrails") or {}
            atr = guardrails.get("atr")
            delta = None
            if ranges and atr:
                middle = (ranges["80"]["low"] + ranges["80"]["high"]) / 2.0
                if float(atr) > 0:
                    delta = calculate_atr_normalized_target(
                        float(projection.get("current") or 0.0),
                        middle,
                        float(atr),
                        round(float(ranges.get("remaining_minutes", 0.0))),
                    )
            card.update(
                {
                    "current": projection.get("current"),
                    "ranges": ranges,
                    "delta_atr_multiple": None if delta is None else round(delta, 3),
                    "state": projection.get("state", "unavailable"),
                    "degraded_reason": projection.get("degraded_reason", ""),
                    "tier": projection.get("tier"),
                    "tier_id": projection.get("tier_id"),
                    "data_age_seconds": projection.get("data_age_seconds"),
                    "calibration": projection.get("calibration"),
                }
            )
            cards.append(card)
        return {
            "ok": True,
            "source": watch.get("source"),
            "badge": watch.get("badge"),
            "as_of": self.clock.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tier": next((card["tier"] for card in cards if card.get("tier")), None),
            "notice": "estimate, not advice",
            "sample_size": len(cards),
            "state": "ok" if any(card.get("ranges") for card in cards) else "insufficient_data",
            "degraded_reason": "",
            "cards": cards,
        }

    def insights(
        self,
        source_id: str,
        symbol: str,
        *,
        sector: str = "",
        news_store: Any = None,
        alert_rows: list[dict[str, Any]] | None = None,
        history_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """At most three deterministic insights with evidence arrays."""
        payload = self.candles(source_id, symbol, interval="5m", limit=300)
        sector_row: dict[str, Any] | None = None
        if sector:
            try:
                board = self.sectors(source_id, news_store=news_store)
            except ChartError:
                board = {}
            needle = sector.strip().lower()
            for row in board.get("sectors", []):
                if needle in {str(row.get("id", "")).lower(), str(row.get("name", "")).lower()}:
                    sector_row = row
                    break
        news: list[dict[str, Any]] = []
        if news_store is not None:
            base = symbol.split(":")[-1].lower()
            try:
                recent = list(news_store.recent(limit=100))
            except Exception:
                recent = []
            for item in recent:
                tickers = {str(value).lower() for value in item.get("matched_tickers") or []}
                if base in tickers:
                    news.append(item)
        win_rate: dict[str, Any] | None = None
        for row in (history_report or {}).get("symbol_insights", []):
            if row.get("symbol") == symbol:
                win_rate = row
                break
        today = self.clock.now().astimezone(IST).date().isoformat()
        alert_count = sum(1 for row in alert_rows or [] if str(row.get("ts", "")).startswith(today))
        return build_insights(
            {
                "symbol": symbol,
                "signal": payload.get("signal"),
                "market": payload.get("market"),
                "freshness": payload.get("freshness"),
                "alert_count": alert_count,
                "win_rate": win_rate,
                "sector": sector_row,
                "news": news,
                "as_of": self.clock.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    def watchlist(self, source_id: str) -> dict[str, Any]:
        source = self.resolve_source(source_id)
        settings = self.settings_provider()
        watchlist_key = self._watchlist_key(source_id)
        if source.id == "demo":
            # The demo replay has one synthetic symbol and saves nothing. It is
            # shown as-is so the read-only hosted demo still has a usable row.
            infos = self._symbols_for(source, settings)
        else:
            # Every saved watchlist is user-curated: only symbols the owner
            # explicitly added are listed and fetched. The full Settings/source
            # universe stays in the symbol picker, but it is never downloaded
            # just to draw the watchlist.
            infos = tuple(
                self._watchlist_info(source, settings, symbol)
                for symbol in self._read_extras().get(watchlist_key, [])
            )
        key = watchlist_key + ":" + ",".join(info.symbol for info in infos)
        now_monotonic = time.monotonic()
        if (
            self._watch_cache is not None
            and self._watch_cache[0] == key
            and now_monotonic - self._watch_cache[1] < 15.0
        ):
            return self._watch_cache[2]

        added = set(self._read_extras().get(watchlist_key, []))
        items: list[dict[str, Any]] = []
        for info in infos[:WATCHLIST_LIMIT]:
            if not info.supported:
                items.append(
                    {
                        "symbol": info.symbol,
                        "label": info.label,
                        "supported": False,
                        "removable": info.symbol in added,
                        "reason": info.reason,
                    }
                )
                continue
            try:
                series = source.fetch(info.symbol, 5, settings)
            except SourceError as exc:
                items.append(
                    {
                        "symbol": info.symbol,
                        "label": info.label,
                        "supported": True,
                        "removable": info.symbol in added,
                        "reason": exc.message,
                    }
                )
                continue
            if not series.candles:
                items.append(
                    {
                        "symbol": info.symbol,
                        "label": info.label,
                        "supported": True,
                        "removable": info.symbol in added,
                        "reason": "No candles returned.",
                    }
                )
                continue
            clean, dropped = filter_candle_sanity(series.candles)
            if not clean:
                items.append(
                    {
                        "symbol": info.symbol,
                        "label": info.label,
                        "supported": True,
                        "removable": info.symbol in added,
                        "reason": "No candle passed the data-quality check.",
                    }
                )
                continue
            last_epoch = clean[-1].time
            last_day = dt.datetime.fromtimestamp(last_epoch, tz=IST).date()
            previous = self._previous_close(source, info.symbol, settings, before=last_day)
            change = change_percent_detail(clean, previous_close=previous)
            closes = [candle.close for candle in clean[-30:]]
            items.append(
                {
                    "symbol": info.symbol,
                    "label": info.label,
                    "supported": True,
                    "removable": info.symbol in added,
                    "last": clean[-1].close,
                    "change_pct": change.value,
                    "change_approx": change.approx,
                    "dropped": dropped,
                    "sparkline": closes,
                    "stale": series.stale,
                    "age_text": age_text(max(0.0, self.clock.now().timestamp() - last_epoch)),
                    "reason": series.message,
                }
            )
        payload = {
            "ok": True,
            "source": source.id,
            "badge": source.badge,
            "items": items,
            "checked_at": self.clock.now().strftime("%H:%M:%S"),
        }
        self._watch_cache = (key, now_monotonic, payload)
        return payload

    # -------------------------------------------------------------------- limits
    def allow_request(self) -> bool:
        now = time.monotonic()
        while self._calls and now - self._calls[0] > 60.0:
            self._calls.popleft()
        if len(self._calls) >= self.rate_limit_per_minute:
            return False
        self._calls.append(now)
        return True

    def clear_caches(self) -> None:
        for source in self.sources.values():
            cache = getattr(source, "cache", None)
            if cache is not None:
                cache.clear()
        self._watch_cache = None


__all__ = [
    "CHART_TYPES",
    "DEFAULT_CANDLES",
    "MAX_CANDLES",
    "RULE_LABELS",
    "ChartService",
    "SignalMeter",
    "build_signal",
    "indicator_frame",
]

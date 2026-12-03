"""Forex (INR pairs) chart source built from a public spot-rate buffer.

The source needs no account, key or Kite dependency. It polls a free public
mid-market rate for one currency pair, appends the sample to a small in-memory
buffer and synthesises ordinary minute candles from it. Yahoo's public 1-minute
candles are used once per pair to seed the buffer with the day's history.

Honesty rule: the badge is ``LIVE`` only while a rate fetched from the live
provider is inside :data:`FOREX_FRESH_SECONDS`. Seeded history, a closed weekend
or a failed request always shows ``DELAYED``. The adapter is read-only: it
fetches rates and never places, modifies or cancels anything.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import requests

from ...config.settings import Settings
from .symbols import FOREX_SYMBOLS, resolve_forex_symbol
from .transforms import from_frame, resample_candles
from .types import Candle, SourceError, SourceSeries, SymbolInfo

log = logging.getLogger(__name__)

#: Free public mid-market rate endpoint. No key and no account.
WISE_RATE_URL = "https://wise.com/rates/live"
#: A live sample older than this makes the source ``DELAYED``.
FOREX_FRESH_SECONDS = 120.0
#: Do not hit the provider more than once per pair in this window.
FOREX_LIVE_TTL_SECONDS = 10.0
#: Keep about four days of minute samples; old buckets are irrelevant here.
FOREX_MAX_SAMPLES = 6000
#: Request timeout for the public rate endpoint.
FOREX_TIMEOUT_SECONDS = 8.0


def default_forex_history(provider_symbol: str, interval: int) -> pd.DataFrame:
    """Yahoo's 1-minute candles, used once to seed the rate buffer.

    Imported lazily from :mod:`sources` because ``sources`` imports this module
    to register the adapter in ``default_sources``.
    """
    from .sources import yfinance_history

    return yfinance_history(provider_symbol, interval)


@dataclass
class _SymbolState:
    """Per-pair buffer and provider bookkeeping, guarded by the source lock."""

    rates: deque[tuple[float, float]] = field(
        default_factory=lambda: deque(maxlen=FOREX_MAX_SAMPLES)
    )
    seeded: bool = False
    last_live_attempt: float = 0.0
    last_live_ts: float = 0.0


def _to_epoch(value: Any, fallback: float) -> float:
    """Convert a provider timestamp (seconds or milliseconds) to epoch seconds."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(number) or number <= 0:
        return fallback
    return number / 1000.0 if number > 1e11 else number


def rates_to_candles(
    rates: list[tuple[float, float]] | tuple[tuple[float, float], ...],
) -> tuple[Candle, ...]:
    """Group ``(epochSeconds, rate)`` samples into minute OHLC candles.

    A rate is a single price, so every sample inside a minute contributes to the
    high/low and the first/last sample become open/close. Volume is zero because
    a spot rate has no traded volume.
    """
    buckets: dict[int, list[tuple[float, float]]] = {}
    for stamp, value in rates:
        minute = int(float(stamp)) // 60 * 60
        buckets.setdefault(minute, []).append((float(stamp), float(value)))
    candles: list[Candle] = []
    for minute in sorted(buckets):
        points = sorted(buckets[minute], key=lambda item: item[0])
        prices = [price for _, price in points]
        candles.append(
            Candle(
                time=minute,
                open=prices[0],
                high=max(prices),
                low=min(prices),
                close=prices[-1],
                volume=0.0,
            )
        )
    return tuple(candles)


@dataclass
class ForexSource:
    """USD/EUR/JPY/GBP against INR, built from a buffered public spot rate."""

    id: str = "forex"
    label: str = "Forex (INR pairs)"
    supports_oi: bool = False
    enabled: bool = True
    #: False: this is a 24x5 market, so the NSE opening-range rule never applies.
    session_based: bool = False
    rate_url: str = WISE_RATE_URL
    http_get: Callable[..., Any] = requests.get
    #: Injectable history loader; ``None`` uses Yahoo via the delayed adapter.
    history: Callable[[str, int], pd.DataFrame] | None = None
    now: Callable[[], float] = time.time
    timeout: float = FOREX_TIMEOUT_SECONDS
    live_ttl: float = FOREX_LIVE_TTL_SECONDS
    fresh_seconds: float = FOREX_FRESH_SECONDS
    _states: dict[str, _SymbolState] = field(default_factory=dict, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _badge_override: str | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------ availability
    @property
    def badge(self) -> str:
        """``LIVE`` only while a provider sample is inside the freshness window."""
        if self._badge_override is not None:
            return self._badge_override
        newest = self._newest_live_ts()
        if newest is None:
            return "DELAYED"
        return "LIVE" if self.now() - newest <= self.fresh_seconds else "DELAYED"

    @badge.setter
    def badge(self, value: str) -> None:
        self._badge_override = str(value)

    @property
    def notice(self) -> str:
        """The honesty sentence shown next to the badge."""
        if self.badge == "LIVE":
            return "Live forex spot rates from a free public provider. Read-only, no orders."
        return "Forex spot rates are delayed. Showing the last known prices."

    def is_available(self) -> bool:
        """Forex needs no account; the badge still tells the truth about age."""
        return True

    def _newest_live_ts(self) -> float | None:
        with self._lock:
            stamps = [
                state.last_live_ts for state in self._states.values() if state.last_live_ts > 0
            ]
        return max(stamps) if stamps else None

    def _state(self, symbol: str) -> _SymbolState:
        with self._lock:
            state = self._states.get(symbol)
            if state is None:
                state = _SymbolState()
                self._states[symbol] = state
            return state

    # ------------------------------------------------------------------ symbols
    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        return FOREX_SYMBOLS

    # ------------------------------------------------------------------- refresh
    def _refresh(self, info: SymbolInfo) -> SourceError | None:
        """Seed history once, fetch a fresh rate when the throttle allows it.

        Returns the live-provider error (if any) so ``fetch`` can raise it when
        the buffer is empty. A seeded buffer is always preferred over a failure.
        """
        now = self.now()
        state = self._state(info.symbol)
        with self._lock:
            need_history = not state.seeded
            should_live = now - state.last_live_attempt >= self.live_ttl
            if should_live:
                state.last_live_attempt = now
            if not need_history and not should_live:
                return None
            state.seeded = True

        if need_history:
            seeded = self._history_rates(info)
            if seeded:
                with self._lock:
                    state.rates.extend(seeded)

        if not should_live:
            return None
        try:
            sample = self._live_rate(info)
        except SourceError as exc:
            return exc
        with self._lock:
            state.rates.append(sample)
            state.last_live_ts = sample[0]
        return None

    def _history_rates(self, info: SymbolInfo) -> list[tuple[float, float]]:
        loader = self.history or default_forex_history
        try:
            frame = loader(info.provider_symbol, 1)
        except Exception as exc:  # a seed is an optimisation, never a requirement
            log.info("forex history seed failed (%s)", type(exc).__name__)
            return []
        try:
            candles = from_frame(frame, provider_interval=1)
        except Exception as exc:
            log.info("forex history seed was unusable (%s)", type(exc).__name__)
            return []
        return [(float(candle.time), float(candle.close)) for candle in candles]

    def _live_rate(self, info: SymbolInfo) -> tuple[float, float]:
        base, target = info.symbol[:-3], info.symbol[-3:]
        try:
            response = self.http_get(
                self.rate_url,
                params={"source": base, "target": target},
                timeout=self.timeout,
                headers={"User-Agent": "kite-alerts/1.0 (local dashboard)"},
            )
        except Exception as exc:
            log.warning("forex rate request failed (%s)", type(exc).__name__)
            raise SourceError(
                "The forex rate provider is temporarily unavailable. Retrying shortly."
            ) from None
        status = int(getattr(response, "status_code", 200) or 200)
        if status == 429:
            raise SourceError(
                "The forex rate provider is rate limited right now. Retrying shortly.",
                retry_after=60.0,
                code="rate_limited",
            )
        if status >= 400:
            raise SourceError(
                "The forex rate provider is temporarily unavailable. Retrying shortly."
            )
        try:
            payload = response.json()
        except ValueError:
            raise SourceError(
                "The forex rate provider sent an unreadable response. Retrying shortly."
            ) from None
        if not isinstance(payload, dict):
            raise SourceError("The forex rate provider sent no usable rate.")
        raw_value = payload.get("value")
        if raw_value is None:
            raise SourceError("The forex rate provider sent no usable rate.")
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            raise SourceError("The forex rate provider sent no usable rate.") from None
        if not math.isfinite(value) or value <= 0:
            raise SourceError("The forex rate provider sent no usable rate.")
        return _to_epoch(payload.get("time"), self.now()), value

    # --------------------------------------------------------------------- fetch
    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries:
        info = resolve_forex_symbol(symbol)
        if not info.supported:
            raise SourceError(info.reason, code="unsupported_symbol")

        live_error = self._refresh(info)
        state = self._state(info.symbol)
        with self._lock:
            snapshot = list(state.rates)
        candles = rates_to_candles(snapshot)
        if not candles:
            if live_error is not None:
                raise live_error
            raise SourceError(
                "No forex rates are available right now. Retrying shortly.",
                retry_after=30.0,
            )

        raw_newest = candles[-1].time
        delay = max(0.0, self.now() - (raw_newest + 60))
        result = candles
        if int(interval) > 1:
            result = resample_candles(candles, int(interval))
        return SourceSeries(
            candles=result,
            provider_interval=1,
            supports_oi=False,
            delay_seconds=delay,
        )


__all__ = [
    "FOREX_FRESH_SECONDS",
    "FOREX_LIVE_TTL_SECONDS",
    "FOREX_MAX_SAMPLES",
    "FOREX_TIMEOUT_SECONDS",
    "WISE_RATE_URL",
    "ForexSource",
    "default_forex_history",
    "rates_to_candles",
]

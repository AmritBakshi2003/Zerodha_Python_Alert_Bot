"""Upstox REST adapter for real-time NSE/BSE candles (the ``nse_live`` source).

This is the primary NSE source when the owner has an Upstox access token. It is
read-only: it fetches historical/intraday candles and never places, modifies or
cancels orders. When the token is absent or expired the chart service silently
falls back to :class:`DelayedNSESource` (Yahoo) and shows the ``DELAYED`` badge,
so live data is never claimed without a working token.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import requests

from ...config.settings import Settings
from .resilience import ProviderCache
from .symbols import all_upstox_symbols
from .transforms import resample_candles
from .types import Candle, RawSeries, SourceError, SourceSeries, SymbolInfo

log = logging.getLogger(__name__)

UPSTOX_INTRADAY_URL = "https://api.upstox.com/v2/historical-candle/intraday"
#: Upstox publishes a 10 requests/second limit per token.
UPSTOX_REQUESTS_PER_SECOND = 10.0
#: The intraday endpoint accepts only ``1minute`` and ``30minute``; the smaller
#: charts are resampled locally from the 1-minute series.
UPSTOX_FETCH_INTERVAL = "1minute"

TOKEN_ENV = "UPSTOX_ACCESS_TOKEN"
EXPIRY_ENV = "UPSTOX_TOKEN_EXPIRY"

MISSING_TOKEN_MESSAGE = (
    "Set UPSTOX_ACCESS_TOKEN in .env to use live NSE data. Delayed NSE is used instead."
)
EXPIRED_TOKEN_MESSAGE = (
    "The Upstox access token has expired. Update UPSTOX_ACCESS_TOKEN. Delayed NSE is used instead."
)
BAD_EXPIRY_MESSAGE = (
    "UPSTOX_TOKEN_EXPIRY is not a valid ISO timestamp. Delayed NSE is used instead."
)


def _parse_expiry(value: str) -> float:
    """Parse an ISO-8601 expiry timestamp into a UTC epoch second."""
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def upstox_connection_state(
    environ: Mapping[str, str] | None = None,
    *,
    now: float | None = None,
) -> tuple[bool, str]:
    """Return ``(available, reason)`` for the Upstox token in the environment.

    ``reason`` is empty when available, otherwise a plain sentence safe to show
    to the user. A missing expiry is accepted: the token is assumed valid until
    Upstox rejects it (the fetch then surfaces a token-rejected message).
    """
    env = os.environ if environ is None else environ
    token = str(env.get(TOKEN_ENV, "") or "").strip()
    if not token:
        return False, MISSING_TOKEN_MESSAGE
    expiry = str(env.get(EXPIRY_ENV, "") or "").strip()
    if not expiry:
        return True, ""
    try:
        expires_at = _parse_expiry(expiry)
    except ValueError:
        return False, BAD_EXPIRY_MESSAGE
    current = time.time() if now is None else now
    if expires_at <= current:
        return False, EXPIRED_TOKEN_MESSAGE
    return True, ""


@dataclass
class TokenBucket:
    """A tiny thread-safe token bucket; ``try_acquire`` never blocks."""

    rate: float = UPSTOX_REQUESTS_PER_SECOND
    capacity: float = UPSTOX_REQUESTS_PER_SECOND
    clock: Callable[[], float] = time.monotonic
    _tokens: float = field(init=False, repr=False)
    _updated: float = field(init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self._tokens = self.capacity
        self._updated = self.clock()

    def try_acquire(self, amount: float = 1.0) -> float:
        """Take one token; return 0 when allowed or the seconds to wait."""
        with self._lock:
            now = self.clock()
            elapsed = max(0.0, now - self._updated)
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
            self._updated = now
            if self._tokens >= amount:
                self._tokens -= amount
                return 0.0
            return (amount - self._tokens) / self.rate


@dataclass
class UpstoxSource:
    """Read-only Upstox candles behind the same ``ChartSource`` interface."""

    id: str = "nse_live"
    label: str = "NSE live (Upstox)"
    supports_oi: bool = True
    session_based: bool = True
    token: str | None = None
    token_expiry: str | None = None
    environ: Mapping[str, str] | None = None
    #: The dashboard's loaded Settings. Preferred over ``environ`` because a
    #: ``.env`` file read by ``load_settings`` is not exported to the process
    #: environment.
    settings_provider: Callable[[], Settings | None] | None = None
    http_get: Callable[..., Any] = requests.get
    cache: ProviderCache = field(
        default_factory=lambda: ProviderCache(ttl=8.0, breaker_threshold=4, breaker_reset=30.0)
    )
    bucket: TokenBucket = field(default_factory=TokenBucket)
    now: Callable[[], float] = time.time
    timeout: float = 8.0
    limit: int = 100
    _enabled_override: bool | None = field(default=None, init=False, repr=False)
    _badge_override: str | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------ availability
    def _env(self, name: str) -> str:
        if name == TOKEN_ENV and self.token is not None:
            return str(self.token).strip()
        if name == EXPIRY_ENV and self.token_expiry is not None:
            return str(self.token_expiry).strip()
        # The dashboard reads .env into Settings; those values never reach
        # os.environ, so ask the settings provider first.
        if self.settings_provider is not None:
            try:
                settings = self.settings_provider()
            except Exception:
                settings = None
            if settings is not None:
                if name == TOKEN_ENV:
                    return settings.upstox_access_token.get_secret_value().strip()
                if name == EXPIRY_ENV:
                    return str(settings.upstox_token_expiry or "").strip()
        env = os.environ if self.environ is None else self.environ
        return str(env.get(name, "") or "").strip()

    @property
    def unavailable_reason(self) -> str:
        """Plain sentence explaining why live NSE is off, or empty when on."""
        state, reason = upstox_connection_state(
            {
                TOKEN_ENV: self._env(TOKEN_ENV),
                EXPIRY_ENV: self._env(EXPIRY_ENV),
            },
            now=self.now(),
        )
        return "" if state else reason

    def is_available(self) -> bool:
        """True only when a token is present and has not expired."""
        return not self.unavailable_reason

    @property
    def enabled(self) -> bool:
        """Always selectable; an unavailable token simply falls back to Yahoo."""
        return True if self._enabled_override is None else self._enabled_override

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled_override = bool(value)

    @property
    def badge(self) -> str:
        """``LIVE`` only while the token works; ``DELAYED`` when falling back."""
        if self._badge_override is not None:
            return self._badge_override
        return "LIVE" if self.is_available() else "DELAYED"

    @badge.setter
    def badge(self, value: str) -> None:
        self._badge_override = str(value)

    @property
    def notice(self) -> str:
        """The honesty sentence every surface shows for this source."""
        if self.is_available():
            return "Live NSE data via Upstox. Read-only market data, no orders."
        return self.unavailable_reason

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        # Every listed NSE company is present. Without a token the source
        # resolver falls back to nse_delayed (badge DELAYED), as before.
        return all_upstox_symbols()

    # -------------------------------------------------------------------- fetch
    def _interval_code(self, interval: int) -> str:
        """The provider interval to request; small charts resample locally."""
        return "30minute" if int(interval) == 30 else UPSTOX_FETCH_INTERVAL

    def _resolve(self, symbol: str, settings: Settings | None) -> SymbolInfo:
        normalized = " ".join(str(symbol).strip().upper().split())
        for info in self.symbols(settings):
            if info.symbol == normalized:
                return info
        return SymbolInfo(
            normalized,
            normalized,
            "",
            supported=False,
            reason="That symbol is not in the Upstox instrument list.",
        )

    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries:
        if not self.is_available():
            raise SourceError(self.unavailable_reason, code="token_unavailable")
        info = self._resolve(symbol, settings)
        if not info.supported:
            raise SourceError(info.reason, code="unsupported_symbol")
        wait = self.bucket.try_acquire()
        if wait > 0:
            raise SourceError(
                "The live NSE source is rate limited right now. Retrying shortly.",
                retry_after=wait,
                code="rate_limited",
            )
        code = self._interval_code(interval)
        key = f"upstox:{info.provider_symbol}:{code}"

        def load() -> RawSeries:
            url = f"{UPSTOX_INTRADAY_URL}/{quote(info.provider_symbol, safe='|')}/{code}"
            try:
                response = self.http_get(
                    url,
                    headers={
                        "Authorization": f"Bearer {self._env(TOKEN_ENV)}",
                        "Accept": "application/json",
                    },
                    timeout=self.timeout,
                )
            except Exception as exc:
                log.warning("upstox request failed (%s)", type(exc).__name__)
                raise SourceError(
                    "The live NSE source is temporarily unavailable. Delayed NSE still works."
                ) from None
            status = int(getattr(response, "status_code", 200) or 200)
            if status in (401, 403):
                raise SourceError(
                    "Upstox rejected the access token. Update UPSTOX_ACCESS_TOKEN.",
                    code="token_rejected",
                )
            if status == 429:
                raise SourceError(
                    "The live NSE source is rate limited right now. Retrying shortly.",
                    retry_after=10.0,
                    code="rate_limited",
                )
            if status >= 400:
                raise SourceError(
                    "The live NSE source is temporarily unavailable. Retrying shortly."
                )
            try:
                payload = response.json()
            except ValueError:
                raise SourceError(
                    "The live NSE source sent an unreadable response. Retrying shortly."
                ) from None
            rows = self._rows(payload)
            if not rows:
                raise SourceError("The live NSE source returned no usable candles.")
            candles = self._parse_rows(rows)
            if not candles:
                raise SourceError("The live NSE source returned no usable candles.")
            provider_interval = 30 if int(interval) == 30 else 1
            last_open = candles[-1].time
            delay = max(0.0, self.now() - (last_open + provider_interval * 60))
            return RawSeries(
                candles=candles,
                provider_interval=provider_interval,
                supports_oi=any(c.oi is not None and c.oi > 0 for c in candles),
                delay_seconds=delay,
            )

        result = self.cache.get(key, load)
        raw: RawSeries = result.value
        candles = raw.candles
        if int(interval) not in (raw.provider_interval, 30):
            candles = resample_candles(candles, int(interval))
        return SourceSeries(
            candles=candles,
            provider_interval=raw.provider_interval,
            supports_oi=raw.supports_oi,
            delay_seconds=raw.delay_seconds,
            stale=result.stale,
            stale_since=int(self.now() - result.age_seconds) if result.stale else None,
            retry_after=result.retry_after,
            message=result.error.message if result.error else "",
        )

    @staticmethod
    def _rows(payload: Any) -> list[Any]:
        """Accept both documented Upstox shapes: ``data.candles`` or ``data``."""
        if not isinstance(payload, dict):
            return []
        if str(payload.get("status", "success")).lower() not in ("", "success"):
            return []
        data = payload.get("data")
        if isinstance(data, dict):
            rows = data.get("candles")
        else:
            rows = data
        return rows if isinstance(rows, list) else []

    @staticmethod
    def _timestamp(value: Any) -> int:
        """Parse an Upstox candle timestamp into UTC epoch seconds.

        Upstox's documented shape is an ISO-8601 string with an IST offset
        (``"2023-10-19T15:15:00+05:30"``). Numeric epochs are accepted too, and
        values large enough to be milliseconds are divided by 1000.
        """
        if isinstance(value, (int, float)):
            number = float(value)
            return int(number / 1000) if number > 1e11 else int(number)
        text = str(value).strip()
        if not text:
            raise ValueError("empty timestamp")
        try:
            number = float(text)
        except ValueError:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            return int(moment.timestamp())
        return int(number / 1000) if number > 1e11 else int(number)

    @classmethod
    def _parse_rows(cls, rows: list[Any]) -> tuple[Candle, ...]:
        """Parse ``[timestamp, open, high, low, close, volume, oi?]`` rows."""
        candles: list[Candle] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 5:
                continue
            try:
                oi: float | None = None
                if len(row) > 6 and row[6] not in (None, ""):
                    oi = float(row[6])
                candles.append(
                    Candle(
                        time=cls._timestamp(row[0]),
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        volume=float(row[5]) if len(row) > 5 else 0.0,
                        oi=oi,
                    )
                )
            except (TypeError, ValueError):
                continue
        candles.sort(key=lambda candle: candle.time)
        return tuple(candles)


__all__ = [
    "BAD_EXPIRY_MESSAGE",
    "EXPIRED_TOKEN_MESSAGE",
    "EXPIRY_ENV",
    "MISSING_TOKEN_MESSAGE",
    "TOKEN_ENV",
    "UPSTOX_FETCH_INTERVAL",
    "UPSTOX_INTRADAY_URL",
    "UPSTOX_REQUESTS_PER_SECOND",
    "TokenBucket",
    "UpstoxSource",
    "upstox_connection_state",
]

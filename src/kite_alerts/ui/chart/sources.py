"""Provider adapters behind the one small ``ChartSource`` interface.

A source returns normalised candles only. It must not touch the alert engine,
the notifier or the alert store, and it must never accept a user-supplied URL.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol

import pandas as pd
import requests

from ...config.settings import Settings
from ...core.clock import IST, to_ist_ts
from ...demo import synthetic_day
from ..hosted import is_hosted
from .forex_source import ForexSource
from .resilience import (
    BINANCE_BREAKER_RESET,
    BINANCE_BREAKER_THRESHOLD,
    ProviderCache,
)
from .symbols import (
    DEMO_SYMBOL,
    all_nse_symbols,
    crypto_symbols,
    lookup_nse,
)
from .transforms import from_frame, resample_candles
from .types import Candle, RawSeries, SourceError, SourceSeries, SymbolInfo
from .upstox_source import UpstoxSource

log = logging.getLogger(__name__)

# Binance public klines need no API key, account or auth. The adapter maps our
# internal ``BTC`` symbol to the ``BTCUSDT`` pair at the fetch call only.
BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
#: Request this many candles; Binance caps ``limit`` at 1000, we keep it small.
BINANCE_CANDLE_LIMIT = 100
# Derived from the advertised symbol universe so the watchlist and the fetch
# allowlist can never drift apart again (they used to list 13 vs 2 pairs).
BINANCE_PAIRS: dict[str, str] = {info.symbol: info.provider_symbol for info in crypto_symbols()}
INTERVALS: tuple[int, ...] = (1, 3, 5, 15)


@dataclass(frozen=True, slots=True)
class Timeframe:
    """One chart zoom level: bar size plus how far back to fetch."""

    code: str
    label: str
    bar_minutes: int
    provider_minutes: int
    provider_interval: str
    period: str
    lookback_days: int


TIMEFRAMES: dict[str, Timeframe] = {
    "1m": Timeframe("1m", "1 min", 1, 1, "1m", "5d", 5),
    "3m": Timeframe("3m", "3 min", 3, 1, "1m", "1mo", 30),
    "5m": Timeframe("5m", "5 min", 5, 5, "5m", "1mo", 30),
    "15m": Timeframe("15m", "15 min", 15, 15, "15m", "1mo", 30),
    "30m": Timeframe("30m", "30 min", 30, 30, "30m", "60d", 60),
    "1D": Timeframe("1D", "1 day", 5, 5, "5m", "1d", 1),
    "7D": Timeframe("7D", "7 days", 30, 30, "30m", "7d", 7),
    "30D": Timeframe("30D", "30 days", 1440, 1440, "1d", "1mo", 30),
    "1Y": Timeframe("1Y", "1 year", 1440, 1440, "1d", "1y", 365),
    "5Y": Timeframe("5Y", "5 year", 10080, 10080, "1wk", "5y", 1826),
    "10Y": Timeframe("10Y", "10 year", 10080, 10080, "1wk", "10y", 3652),
    "MAX": Timeframe("MAX", "lifetime", 43200, 43200, "1mo", "max", 36500),
    "ALL": Timeframe("ALL", "lifetime", 43200, 43200, "1mo", "max", 36500),
}

_LEGACY_INTERVAL_CODES = {1: "1m", 3: "3m", 5: "5m", 15: "15m"}


def resolve_timeframe(value: str | int) -> Timeframe:
    """Resolve a UI code or a legacy integer minute interval."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = _LEGACY_INTERVAL_CODES.get(value, str(value))
    raw = str(value).strip()
    if raw.isdigit() and int(raw) in _LEGACY_INTERVAL_CODES:
        raw = _LEGACY_INTERVAL_CODES[int(raw)]
    timeframe = TIMEFRAMES.get(raw) or TIMEFRAMES.get(raw.upper()) or TIMEFRAMES.get(raw.lower())
    if timeframe is None:
        raise ValueError(f"Unknown chart timeframe {value!r}")
    return timeframe


def to_binance_symbol(pair: str) -> str:
    """Convert an internal pair label (``BTC/USDT``) to a Binance symbol.

    Binance klines take a single concatenated symbol (``BTCUSDT``), so the
    ``/`` separator used on the UI side is removed here, never earlier.
    """
    return str(pair).strip().upper().replace("/", "").replace("-", "").replace(" ", "")


class ChartSource(Protocol):
    """The only interface the service and the routes know.

    ``id`` is stable and used by the picker; ``badge`` is the mandatory honesty
    label; ``session_based`` is false for 24/7 crypto so the NSE opening-range
    rule is not pretended to apply. ``fetch`` raises :class:`SourceError` with a
    plain message and never leaks a URL or a provider body.
    """

    id: str
    label: str
    badge: str
    supports_oi: bool
    enabled: bool
    session_based: bool

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]: ...

    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries: ...


def _normalise_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame()
    renamed = {str(column).lower(): column for column in frame.columns}
    if not {"open", "high", "low", "close"} <= set(renamed):
        return pd.DataFrame()
    result = pd.DataFrame(
        {
            "open": frame[renamed["open"]],
            "high": frame[renamed["high"]],
            "low": frame[renamed["low"]],
            "close": frame[renamed["close"]],
        }
    )
    result["volume"] = frame[renamed["volume"]] if "volume" in renamed else 0.0
    result.index = frame.index
    return result.dropna(subset=["open", "high", "low", "close"])


def _prepare_yfinance_cache(yf: Any) -> None:
    """Point yfinance's timezone cache at a writable directory on Vercel/hosted.

    yfinance stores a ``tz`` cache next to its package (or in the user's home).
    A hosted bundle is read-only apart from ``/tmp``, so the first request would
    fail with ``PermissionError`` (H1). Locally this is a no-op: the default
    location is writable and keeps its cache across runs.
    """
    # Detect Vercel (read-only FS) even when KITE_ALERTS_HOSTED is not set.
    # Vercel sets VERCEL=1 and VERCEL_ENV=production.
    import os

    on_vercel = os.environ.get("VERCEL") == "1"
    if not is_hosted() and not on_vercel:
        return
    setter = getattr(yf, "set_tz_cache_location", None)
    if setter is None:  # pragma: no cover - very old yfinance
        return
    target = Path("/tmp/yfinance-cache")
    try:
        target.mkdir(parents=True, exist_ok=True)
        setter(str(target))
    except (AttributeError, OSError, TypeError):
        # A missing cache only costs a re-download; never fail the request.
        log.info("yfinance timezone cache could not be redirected")


def yfinance_history(
    provider_symbol: str, interval: int, period: str | None = None
) -> pd.DataFrame:
    """Default delayed-NSE fetch. Imported lazily so the bot never needs yfinance."""
    import yfinance as yf

    _prepare_yfinance_cache(yf)
    if period is None:
        period = "5d" if interval == 1 else "1mo"
    native = {1440: "1d", 10080: "1wk", 43200: "1mo"}.get(interval, f"{interval}m")
    frame = yf.Ticker(provider_symbol).history(
        period=period,
        interval=native,
        auto_adjust=False,
        actions=False,
    )
    return _normalise_frame(frame)


def _delay_seconds(candles: tuple[Candle, ...], interval: int, now: float) -> float | None:
    if not candles:
        return None
    return max(0.0, now - (candles[-1].time + interval * 60))


@dataclass
class DelayedNSESource:
    id: str = "nse_delayed"
    label: str = "Delayed NSE"
    badge: str = "DELAYED"
    supports_oi: bool = False
    enabled: bool = True
    session_based: bool = True
    history: Callable[..., pd.DataFrame] = yfinance_history
    cache: ProviderCache = field(default_factory=lambda: ProviderCache(ttl=8.0))
    now: Callable[[], float] = lambda: time.time()

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        # The chart picker lists every listed NSE company. Alert scope is
        # separately driven by UiContext._source_symbols(), not by this list.
        return all_nse_symbols()

    def fetch(
        self,
        symbol: str,
        interval: int,
        settings: Settings | None,
        timeframe: Timeframe | None = None,
    ) -> SourceSeries:
        configured = settings.symbols if settings is not None else ()
        info = lookup_nse(configured, symbol)
        if not info.supported:
            raise SourceError(info.reason, code="unsupported_symbol")
        tf = timeframe or resolve_timeframe(interval)
        provider_interval = tf.provider_minutes
        key = f"nse:{info.provider_symbol}:{provider_interval}:{tf.code}"

        def load() -> RawSeries:
            try:
                frame = self.history(info.provider_symbol, provider_interval, tf.period)
            except TypeError:
                # Older injected history doubles accept only (symbol, interval).
                frame = self.history(info.provider_symbol, provider_interval)
            except Exception as exc:
                log.warning("delayed NSE fetch failed (%s)", type(exc).__name__)
                raise SourceError(
                    "Delayed NSE data is temporarily unavailable. Retrying shortly."
                ) from None
            candles = from_frame(frame, provider_interval=provider_interval)
            if not candles:
                raise SourceError(
                    f"Delayed NSE returned no candles for {info.label}. The symbol may be "
                    "invalid, or the market may not have traded yet."
                )
            return RawSeries(
                candles=candles,
                provider_interval=provider_interval,
                supports_oi=False,
                delay_seconds=_delay_seconds(candles, provider_interval, self.now()),
            )

        result = self.cache.get(key, load)
        raw: RawSeries = result.value
        candles = (
            resample_candles(raw.candles, tf.bar_minutes)
            if provider_interval != tf.bar_minutes
            else raw.candles
        )
        return SourceSeries(
            candles=candles,
            provider_interval=raw.provider_interval,
            supports_oi=False,
            delay_seconds=raw.delay_seconds,
            stale=result.stale,
            stale_since=int(self.now() - result.age_seconds) if result.stale else None,
            retry_after=result.retry_after,
            message=result.error.message if result.error else "",
        )


@dataclass
class CryptoShowcaseSource:
    id: str = "crypto_showcase"
    label: str = "Crypto showcase"
    badge: str = "SHOWCASE"
    supports_oi: bool = False
    enabled: bool = True
    session_based: bool = False
    http_get: Callable[..., Any] = requests.get
    cache: ProviderCache = field(
        default_factory=lambda: ProviderCache(
            ttl=1.5,
            breaker_threshold=BINANCE_BREAKER_THRESHOLD,
            breaker_reset=BINANCE_BREAKER_RESET,
        )
    )
    now: Callable[[], float] = lambda: time.time()
    timeout: float = 8.0
    limit: int = BINANCE_CANDLE_LIMIT

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        return crypto_symbols()

    def _pair(self, symbol: str) -> str:
        normalized = str(symbol).strip().upper()
        if normalized not in BINANCE_PAIRS:
            raise SourceError(
                "That symbol is not part of the crypto showcase pair list.",
                code="unsupported_symbol",
            )
        return to_binance_symbol(BINANCE_PAIRS[normalized])

    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries:
        pair = self._pair(symbol)
        tf = timeframe or resolve_timeframe(interval)
        provider_interval = tf.provider_minutes
        binance_interval = {
            1440: "1d",
            10080: "1w",
            43200: "1M",
        }.get(provider_interval, f"{provider_interval}m")
        key = f"binance:{pair}:{binance_interval}:{tf.code}"

        def load() -> RawSeries:
            params: dict[str, Any] = {
                "symbol": pair,
                "interval": binance_interval,
                "limit": (
                    min(1000, max(self.limit, tf.lookback_days))
                    if tf.bar_minutes >= 1440
                    else self.limit
                ),
            }
            if tf.bar_minutes >= 1440:
                params["startTime"] = int((self.now() - min(tf.lookback_days, 3650) * 86400) * 1000)
            try:
                response = self.http_get(
                    BINANCE_KLINES_URL,
                    params=params,
                    timeout=self.timeout,
                    headers={"User-Agent": "kite-alerts/1.0 (local dashboard)"},
                )
            except Exception as exc:
                log.warning("crypto provider request failed (%s)", type(exc).__name__)
                raise SourceError(
                    "The crypto showcase is temporarily unavailable. Delayed NSE still works."
                ) from None
            status = int(getattr(response, "status_code", 200) or 200)
            if status in (418, 429):
                # 418 is Binance's temporary IP ban; both mean "back off".
                raise SourceError(
                    "The crypto showcase is rate limited right now. Retrying shortly.",
                    retry_after=30.0,
                    code="rate_limited",
                )
            if status >= 400:
                raise SourceError(
                    "The crypto showcase is temporarily unavailable. Retrying shortly."
                )
            try:
                payload = response.json()
            except ValueError:
                raise SourceError(
                    "The crypto showcase sent an unreadable response. Retrying shortly."
                ) from None
            if isinstance(payload, dict):
                # Binance reports errors as {"code": ..., "msg": ...}.
                raise SourceError(
                    "The crypto showcase is temporarily unavailable. Retrying shortly."
                )
            if not isinstance(payload, list):
                raise SourceError("The crypto showcase sent no candles.")
            candles = self._parse_rows(payload)
            if not candles:
                raise SourceError("The crypto showcase returned no usable candles.")
            return RawSeries(
                candles=candles,
                provider_interval=provider_interval,
                supports_oi=False,
                delay_seconds=_delay_seconds(candles, provider_interval, self.now()),
            )

        result = self.cache.get(key, load)
        raw: RawSeries = result.value
        candles = (
            resample_candles(raw.candles, tf.bar_minutes)
            if provider_interval != tf.bar_minutes
            else raw.candles
        )
        return SourceSeries(
            candles=candles,
            provider_interval=raw.provider_interval,
            supports_oi=False,
            delay_seconds=raw.delay_seconds,
            stale=result.stale,
            stale_since=int(self.now() - result.age_seconds) if result.stale else None,
            retry_after=result.retry_after,
            message=result.error.message if result.error else "",
        )

    @staticmethod
    def _parse_rows(rows: list[Any]) -> tuple[Candle, ...]:
        """Parse Binance klines rows.

        Each row is ``[openTimeMs, open, high, low, close, volume, closeTimeMs,
        ...]``. Binance timestamps are milliseconds, so they are divided by
        1000 to obtain the UTC epoch seconds every other adapter uses.
        """
        candles: list[Candle] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 5:
                continue
            try:
                candles.append(
                    Candle(
                        time=int(int(row[0]) // 1000),
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        volume=float(row[5]) if len(row) > 5 else 0.0,
                    )
                )
            except (TypeError, ValueError):
                continue
        candles.sort(key=lambda candle: candle.time)
        return tuple(candles)


@dataclass
class DemoSource:
    id: str = "demo"
    label: str = "Demo replay"
    badge: str = "DEMO"
    supports_oi: bool = True
    enabled: bool = True
    session_based: bool = True

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        return (DEMO_SYMBOL,)

    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries:
        if str(symbol).strip().upper() != DEMO_SYMBOL.symbol:
            raise SourceError(
                "The demo replay has one synthetic symbol: DEMO:FUT.",
                code="unsupported_symbol",
            )
        frame = synthetic_day()
        if frame.empty:
            raise SourceError("The demo data could not be built.")
        last_day = frame.index.date[-1]
        session = frame[frame.index.date == last_day]
        candles = from_frame(session, provider_interval=1)
        if interval != 1:
            candles = resample_candles(candles, interval)
        return SourceSeries(
            candles=candles,
            provider_interval=1,
            supports_oi=True,
        )


@dataclass
class KiteLiveSource:
    id: str = "kite_live"
    label: str = "Kite live"
    supports_oi: bool = True
    session_based: bool = True
    feed_provider: Callable[[], Any] | None = None
    _enabled: bool | None = None
    _badge: str | None = None

    def _view(self) -> Any:
        """The feed's availability answer, or ``None`` when it cannot speak.

        A feed with an ``availability()`` method owns every word and badge this
        source shows (F5); older doubles that only have ``status()`` fall back
        to a state→badge map so they can never invent a fresh "LIVE".
        """
        feed = self.feed_provider() if self.feed_provider else None
        if feed is None:
            return None
        availability = getattr(feed, "availability", None)
        if availability is not None:
            return availability()
        # Legacy: derive the same shape from status() so the badge stays honest.
        status = feed.status()
        from ..live_feed import _BADGE_BY_STATE

        state = str(getattr(status, "state", "") or "")
        badge = _BADGE_BY_STATE.get(state, "LIVE" if not state else "OFF")
        notice = str(getattr(status, "reason", "") or "")
        return SimpleNamespace(
            state=state,
            enabled=state not in ("disconnected", "no_plan", "token_expired"),
            badge=badge,
            notice=notice,
        )

    @property
    def availability_state(self) -> str:
        """The feed state this source was rendered from ("" when unknown)."""
        if self._enabled is not None and self.feed_provider is None:
            return ""
        try:
            view = self._view()
            if view is not None:
                return str(getattr(view, "state", "") or "")
        except Exception:
            return ""
        return ""

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        try:
            view = self._view()
            if view is not None:
                # One answer for every surface (F5).
                return bool(view.enabled)
        except Exception:
            return False
        return False

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    @property
    def notice(self) -> str:
        """The sentence every surface shows for this source, or an empty string."""
        try:
            view = self._view()
            if view is not None:
                return str(getattr(view, "notice", "") or "")
        except Exception:
            return ""
        return "Connect to Zerodha to use live Kite market data."

    @property
    def badge(self) -> str:
        if self._badge is not None:
            return self._badge
        try:
            feed = self.feed_provider() if self.feed_provider else None
            if feed is not None and getattr(feed, "is_simulated", False):
                return "SIMULATED"
            view = self._view()
            if view is not None:
                return str(getattr(view, "badge", "") or "OFF")
        except Exception:
            pass
        return "LIVE"

    @badge.setter
    def badge(self, value: str) -> None:
        self._badge = value

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]:
        try:
            feed = self.feed_provider() if self.feed_provider else None
            if feed is not None and getattr(feed, "is_simulated", False):
                from ..simulator import SIMULATOR_SYMBOLS

                return SIMULATOR_SYMBOLS
        except Exception:
            pass
        configured = settings.symbols if settings is not None else ()
        if not configured:
            from .symbols import DEFAULT_NSE_SYMBOLS

            configured = DEFAULT_NSE_SYMBOLS
        res: list[SymbolInfo] = []
        for s in configured:
            sym = str(s).strip().upper()
            label = sym.split(":", 1)[1] if ":" in sym else sym
            res.append(SymbolInfo(sym, label, sym))
        return tuple(res)

    def fetch(
        self, symbol: str, interval: int, settings: Settings | None, timeframe: Any = None
    ) -> SourceSeries:
        feed = self.feed_provider() if self.feed_provider else None
        if feed is None:
            raise SourceError(
                "Live Kite data is not available here. The delayed NSE source works now.",
                code="feed_unavailable",
            )
        if not self.enabled:
            reason = "Live Kite feed is not currently connected."
            availability = getattr(feed, "availability", None)
            if availability is not None:
                reason = availability().notice
            else:
                st = feed.status()
                if st.reason:
                    reason = st.reason
            raise SourceError(reason, code="feed_unavailable")

        raw_list = feed.bootstrap_data_for(symbol)
        candles: list[Candle] = []
        for item in raw_list:
            if isinstance(item, dict):
                candles.append(
                    Candle(
                        time=int(item["time"]),
                        open=float(item["open"]),
                        high=float(item["high"]),
                        low=float(item["low"]),
                        close=float(item["close"]),
                        volume=float(item.get("volume", 0.0)),
                        oi=float(item["oi"]) if item.get("oi") is not None else None,
                    )
                )

        builder = getattr(feed, "_builder", None)
        if builder is not None:
            try:
                now_ist = pd.Timestamp.now(tz=IST)
                pending_candles = builder.pending(now_ist + pd.Timedelta(minutes=1))
                seen_times = {c.time for c in candles}
                for pc in pending_candles:
                    if pc.symbol.upper() == symbol.upper():
                        epoch = int(to_ist_ts(pc.time).timestamp())
                        if epoch not in seen_times:
                            candles.append(
                                Candle(
                                    time=epoch,
                                    open=float(pc.open),
                                    high=float(pc.high),
                                    low=float(pc.low),
                                    close=float(pc.close),
                                    volume=float(pc.volume),
                                    oi=float(pc.oi) if pc.oi else None,
                                )
                            )
                            seen_times.add(epoch)
            except Exception:
                pass

        candles.sort(key=lambda c: c.time)
        if not candles:
            raise SourceError(
                f"Waiting for live ticks for {symbol}...",
                code="waiting_for_ticks",
                retry_after=2.0,
            )

        c_tuple = tuple(candles)
        if interval != 1:
            c_tuple = resample_candles(c_tuple, interval)

        has_oi = any(c.oi is not None and c.oi > 0 for c in c_tuple)
        st = feed.status()
        return SourceSeries(
            candles=c_tuple,
            provider_interval=1,
            supports_oi=has_oi,
            delay_seconds=0.0,
            stale=(st.state == "stale"),
            message=st.reason if st.state == "stale" else "",
        )


def default_sources() -> dict[str, ChartSource]:
    return {
        "nse_live": UpstoxSource(),
        "nse_delayed": DelayedNSESource(),
        "forex": ForexSource(),
        "crypto_showcase": CryptoShowcaseSource(),
        "demo": DemoSource(),
        "kite_live": KiteLiveSource(),
    }


__all__ = [
    "BINANCE_KLINES_URL",
    "BINANCE_PAIRS",
    "INTERVALS",
    "TIMEFRAMES",
    "ChartSource",
    "CryptoShowcaseSource",
    "DelayedNSESource",
    "DemoSource",
    "ForexSource",
    "KiteLiveSource",
    "Timeframe",
    "UpstoxSource",
    "default_sources",
    "resolve_timeframe",
    "to_binance_symbol",
    "yfinance_history",
]

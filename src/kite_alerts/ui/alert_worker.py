"""Background worker that turns closed chart candles into labelled alerts.

Only sources the owner explicitly activates are evaluated. It is display-only:
rows go to the separate ``ui_alerts`` store and, for opted-in sources, to an
optional in-app notification callback — never to the bot's notifier.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ..core.calendar import SessionWindow
from ..core.clock import IST
from .multi_source_alerts import SourceAlert, evaluate_frame
from .multi_source_store import SOURCE_ALERT_RETENTION_DAYS, MultiSourceAlertStore

log = logging.getLogger(__name__)

CandleRow = Mapping[str, Any]


def _number(value: Any) -> float:
    """Chart candles can carry ``None`` for volume/OI; indicators need a float."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if result == result else 0.0  # NaN -> 0


def candles_to_frame(candles: Sequence[CandleRow]) -> pd.DataFrame:
    """Build the indicator frame the evaluator expects from chart candles."""
    if not candles:
        return pd.DataFrame()
    index = pd.to_datetime([int(row["time"]) for row in candles], unit="s", utc=True).tz_convert(
        IST
    )
    columns = ("open", "high", "low", "close", "volume")
    frame = pd.DataFrame(
        {name: [_number(row.get(name)) for row in candles] for name in columns},
        index=index,
    )
    frame["oi"] = [_number(row.get("oi")) for row in candles]
    return frame


@dataclass
class SourceAlertWorker:
    store: MultiSourceAlertStore
    fetcher: Callable[[str], Mapping[str, Sequence[CandleRow]]]
    sources: tuple[str, ...]
    interval_seconds: float = 30.0
    clock: Callable[[], pd.Timestamp] = lambda: pd.Timestamp.now(tz=IST)
    #: Maps a configured source to the one that actually serves it (for example
    #: ``nse_live`` -> ``nse_delayed`` when the Upstox token is missing). This
    #: keeps a falling-back lane from ever being labelled LIVE.
    source_resolver: Callable[[str], str] = lambda source: source
    #: Returns the honesty badge the serving source has *right now*. Forex uses
    #: it so an aged rate is stored as DELAYED even though its profile says LIVE.
    badge_resolver: Callable[[str], str] | None = None
    notify_sources: tuple[str, ...] = ()
    on_notify: Callable[[SourceAlert], None] | None = None
    session: SessionWindow = field(default_factory=SessionWindow)
    _last: dict[tuple[str, str], str] = field(default_factory=dict, init=False)
    #: When the last full pass finished; ``None`` before the worker ever ran.
    _last_poll: str | None = field(default=None, init=False)
    #: Guards ``_last`` and ``_last_poll`` because ``step()`` runs on the worker
    #: thread while the dashboard reads ``snapshot()`` on a request thread.
    _state_lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)

    def snapshot(self) -> dict[str, Any]:
        """Read-only view of the last poll and the latest candle per source.

        ``last_candle_ts`` maps the *serving* source to the newest closed candle
        it has yielded, so a fallback (``nse_live`` -> ``nse_delayed``) is
        reported under the lane that actually produced it.
        """
        with self._state_lock:
            last_poll = self._last_poll
            seen = dict(self._last)
        latest: dict[str, str] = {}
        for (source, _symbol), stamp in seen.items():
            if stamp and (source not in latest or stamp > latest[source]):
                latest[source] = stamp
        return {"last_poll_ts": last_poll, "last_candle_ts": latest}

    def start(self) -> None:
        if not self.sources or self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._loop, name="kite-alerts-source-alerts", daemon=True
        )
        self._thread.start()

    def _loop(self) -> None:
        # Evaluate once at startup; waiting a full interval first meant a fresh
        # dashboard showed an empty alert feed for up to 30 seconds.
        if not self._stop.is_set():
            self.step()
        while not self._stop.wait(max(0.1, self.interval_seconds)):
            self.step()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=max(0.0, timeout))

    def step(self, *, now: pd.Timestamp | None = None) -> int:
        """One deterministic pass; returns the number of alerts recorded."""
        moment = now or self.clock()
        recorded = 0
        for requested in self.sources:
            source = self.source_resolver(requested)
            try:
                series = self.fetcher(source)
            except Exception as exc:  # a provider must never stop other sources
                log.warning("source alert fetch failed (%s): %s", source, type(exc).__name__)
                continue
            badge: str | None = None
            if self.badge_resolver is not None:
                try:
                    badge = self.badge_resolver(source) or None
                except Exception:
                    badge = None
            for symbol, candles in series.items():
                try:
                    frame = candles_to_frame(candles)
                except Exception as exc:
                    log.warning(
                        "bad candle payload (%s/%s): %s", source, symbol, type(exc).__name__
                    )
                    continue
                if frame.empty:
                    continue
                stamp = str(frame.index[-1].isoformat())
                key = (source, symbol)
                with self._state_lock:
                    if self._last.get(key) == stamp:
                        continue  # only newly closed candles are evaluated
                    self._last[key] = stamp
                try:
                    if source == "nse_model":
                        from ..prediction.nse_model import evaluate_nse

                        alert = evaluate_nse(symbol, frame)
                    elif source == "crypto_model":
                        from ..prediction.crypto_model import evaluate_crypto

                        alert = evaluate_crypto(symbol, frame)
                    else:
                        if badge is None:
                            alert = evaluate_frame(source, symbol, frame, session=self.session)
                        else:
                            alert = evaluate_frame(
                                source, symbol, frame, session=self.session, badge=badge
                            )
                except Exception as exc:
                    log.warning(
                        "source alert evaluation failed (%s): %s", source, type(exc).__name__
                    )
                    continue
                if alert is None:
                    continue
                try:
                    if self.store.record(alert):
                        recorded += 1
                except OSError:
                    log.info("source alert could not be persisted on this filesystem")
                if source in self.notify_sources and self.on_notify is not None:
                    self.on_notify(alert)
        try:
            self.store.prune(days=SOURCE_ALERT_RETENTION_DAYS, now=moment)
        except OSError:
            log.info("source alert history could not be pruned on this filesystem")
        with self._state_lock:
            self._last_poll = str(moment.isoformat())
        return recorded

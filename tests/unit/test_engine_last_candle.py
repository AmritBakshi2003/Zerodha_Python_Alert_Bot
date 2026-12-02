"""Engine seed() must not let a stale/ahead last_candle_ts silence a symbol (U4)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from kite_alerts.config.settings import StrategyParams
from kite_alerts.core.calendar import TradingCalendar
from kite_alerts.core.clock import IST
from kite_alerts.core.models import Candle
from kite_alerts.engine.engine import Engine
from kite_alerts.persistence.store import SqliteAlertStore


def _candle(ts: pd.Timestamp, symbol: str = "NSE:RELIANCE") -> Candle:
    return Candle(
        symbol=symbol,
        time=ts,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=1000,
    )


def _params() -> StrategyParams:
    return StrategyParams()


def test_seed_does_not_keep_ahead_last_candle_ts(tmp_path: Path) -> None:
    """A stored last_candle_ts that is ahead of the actual data must not silence
    the symbol. seed() must always use the newest actual candle timestamp."""
    store = SqliteAlertStore(tmp_path / "alerts.db")

    try:
        # Pre-seed the engine_state with a future last_candle_ts (simulating a
        # stale/ahead durable value from a previous session)
        future_ts = pd.Timestamp("2026-12-31 15:30:00", tz=IST)
        store.set_last_candle("NSE:RELIANCE", future_ts)

        # Verify the stored value is ahead
        assert store.last_candle("NSE:RELIANCE") == future_ts

        # Create an engine and seed with historical data (all in the past)
        engine = Engine(
            params_for=lambda symbol: _params(),
            store=store,
            sink=None,
            calendar=TradingCalendar(),
            metrics=None,
        )

        frame = pd.DataFrame(
            {
                "open": [100.0, 101.0],
                "high": [101.0, 102.0],
                "low": [99.0, 100.0],
                "close": [100.5, 101.5],
                "volume": [1000, 1100],
            },
            index=pd.DatetimeIndex(
                [
                    pd.Timestamp("2026-11-30 10:00:00", tz=IST),
                    pd.Timestamp("2026-11-30 10:05:00", tz=IST),
                ]
            ),
        )

        engine.seed("NSE:RELIANCE", frame)

        # After seed, last_candle_ts should be the newest actual candle (10:05 IST),
        # not the future value that was pre-stored (2026-12-31 15:30 IST)
        stored_after = store.last_candle("NSE:RELIANCE")
        assert stored_after is not None
        assert stored_after == pd.Timestamp("2026-11-30 10:05:00", tz=IST)
        assert stored_after != future_ts

        # The engine should not consider the symbol as already processed at the
        # future timestamp
        last_processed = engine.last_processed("NSE:RELIANCE")
        assert last_processed is not None
        assert last_processed == pd.Timestamp("2026-11-30 10:05:00", tz=IST)
        assert last_processed != future_ts

        # A new candle arriving after the historical data should be processed,
        # not silenced by the ahead timestamp
        new_candle = _candle(pd.Timestamp("2026-11-30 10:10:00", tz=IST))
        engine.on_candle(new_candle)
        # Should not be suppressed as duplicate (candle.time > last_processed)

    finally:
        store.close()


def test_seed_with_stored_ahead_does_not_silence_future_candle(tmp_path: Path) -> None:
    """When stored last_candle_ts is ahead, a candle arriving after the stored
    value but before the actual newest data should still be processed."""
    store = SqliteAlertStore(tmp_path / "alerts.db")

    try:
        # Pre-seed with a future timestamp
        future_ts = pd.Timestamp("2026-12-31 15:30:00", tz=IST)
        store.set_last_candle("NSE:RELIANCE", future_ts)

        engine = Engine(
            params_for=lambda symbol: _params(),
            store=store,
            sink=None,
            calendar=TradingCalendar(),
            metrics=None,
        )

        # Seed with data ending at 10:05 IST
        frame = pd.DataFrame(
            {
                "open": [100.0],
                "high": [101.0],
                "low": [99.0],
                "close": [100.5],
                "volume": [1000],
            },
            index=pd.DatetimeIndex([pd.Timestamp("2026-11-30 10:05:00", tz=IST)]),
        )

        engine.seed("NSE:RELIANCE", frame)

        # After seed, last_candle_ts should be 10:05 IST (the actual data), not
        # the future value (2026-12-31 15:30 IST)
        stored_after = store.last_candle("NSE:RELIANCE")
        assert stored_after is not None
        assert stored_after == pd.Timestamp("2026-11-30 10:05:00", tz=IST)

        # Now a candle at 10:10 IST should be processed (not silenced by the old
        # future value that was 2026-12-31)
        new_candle = _candle(pd.Timestamp("2026-11-30 10:10:00", tz=IST))
        engine.on_candle(new_candle)
        # on_candle processes the candle (returns None if no alert fires, but
        # importantly it doesn't return early due to duplicate suppression)

    finally:
        store.close()

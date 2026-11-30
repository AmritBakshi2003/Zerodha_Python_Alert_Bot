from __future__ import annotations

import pandas as pd
import pytest

from kite_alerts.core.models import Side
from kite_alerts.ui.alert_worker import SourceAlertWorker, candles_to_frame
from kite_alerts.ui.multi_source_alerts import SourceAlert
from kite_alerts.ui.multi_source_store import MultiSourceAlertStore


class TestSourceAlertWorker:
    def test_step_is_deterministic_and_evaluates_each_closed_candle_once(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        base = int(pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata").timestamp())
        candles = [
            {
                "time": base + minute * 60,
                "open": 100 + minute,
                "high": 101 + minute,
                "low": 99 + minute,
                "close": 100 + minute,
                "volume": 1000,
                "oi": 0,
            }
            for minute in range(50)
        ]

        def fetch(source: str) -> dict[str, list[dict]]:
            return {"NSE:TEST": candles}

        calls: list[str] = []

        def fake(source: str, symbol: str, frame: pd.DataFrame, session=None) -> SourceAlert:
            calls.append(source)
            return SourceAlert(
                source_id=source,
                symbol=symbol,
                side=Side.BUY,
                ts=frame.index[-1],
                price=float(frame["close"].iloc[-1]),
                reasons=("test",),
                rules_used=(),
                rules_available=3,
            )

        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", fake)
        worker = SourceAlertWorker(
            store=store,
            fetcher=fetch,
            sources=("nse_delayed",),
            clock=lambda: pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata"),
        )
        now = pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")
        assert worker.step(now=now) == 1
        assert worker.step(now=now) == 0  # same closed candle: no re-evaluation
        assert calls == ["nse_delayed"]

    def test_none_numeric_values_are_coerced_to_zero(self) -> None:
        frame = candles_to_frame(
            [
                {
                    "time": int(pd.Timestamp("2026-11-29 10:00", tz="UTC").timestamp()),
                    "open": 1,
                    "high": 2,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": None,
                    "oi": None,
                }
            ]
        )
        assert float(frame["volume"].iloc[0]) == 0.0
        assert float(frame["oi"].iloc[0]) == 0.0

    def test_frames_use_ist_and_all_ohlc_fields(self) -> None:
        frame = candles_to_frame(
            [
                {
                    "time": int(pd.Timestamp("2026-11-29 10:00", tz="UTC").timestamp()),
                    "open": 1,
                    "high": 2,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": 10,
                }
            ]
        )
        assert str(frame.index[0].tz) == "Asia/Kolkata"
        assert list(frame.columns) == ["open", "high", "low", "close", "volume", "oi"]

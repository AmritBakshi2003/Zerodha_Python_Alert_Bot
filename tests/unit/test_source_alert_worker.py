from __future__ import annotations

import pandas as pd
import pytest

from kite_alerts.core.models import Side
from kite_alerts.ui.alert_worker import SourceAlertWorker, candles_to_frame
from kite_alerts.ui.multi_source_alerts import SourceAlert
from kite_alerts.ui.multi_source_store import SOURCE_ALERT_RETENTION_DAYS, MultiSourceAlertStore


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

    def test_no_candles_is_an_empty_frame(self) -> None:
        assert candles_to_frame([]).empty


class _FakeStore:
    """Store stub whose record/prune can be made to fail on demand."""

    def __init__(self, *, record_error: bool = False, prune_error: bool = False) -> None:
        self.record_error = record_error
        self.prune_error = prune_error
        self.recorded: list[SourceAlert] = []
        self.pruned: list[int] = []

    def record(self, alert: SourceAlert) -> bool:
        if self.record_error:
            raise OSError("read-only filesystem")
        self.recorded.append(alert)
        return True

    def prune(self, *, days: int, now: pd.Timestamp) -> None:
        self.pruned.append(days)
        if self.prune_error:
            raise OSError("read-only filesystem")


def _candles(count: int = 3) -> list[dict[str, object]]:
    base = int(pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata").timestamp())
    return [
        {
            "time": base + minute * 60,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1000,
            "oi": 0,
        }
        for minute in range(count)
    ]


def _alert(source: str, symbol: str, frame: pd.DataFrame, session=None, badge=None) -> SourceAlert:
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


class TestSourceAlertWorkerErrorPaths:
    def test_a_failing_fetcher_skips_only_that_source(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = _FakeStore()

        def fetch(source: str) -> dict[str, list[dict[str, object]]]:
            if source == "forex":
                raise RuntimeError("provider down")
            return {"BTC": _candles()}

        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(store=store, fetcher=fetch, sources=("forex", "crypto_showcase"))
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 1
        assert worker.snapshot()["last_candle_ts"] == {
            "crypto_showcase": pd.Timestamp("2026-11-29 10:02", tz="Asia/Kolkata").isoformat()
        }

    def test_a_badge_resolver_value_reaches_the_evaluator(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: dict[str, object] = {}

        def fake(source: str, symbol: str, frame: pd.DataFrame, session=None, badge=None):
            seen["badge"] = badge
            return _alert(source, symbol, frame)

        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", fake)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"EURINR": _candles()},
            sources=("forex",),
            badge_resolver=lambda _source: "DELAYED",
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 1
        assert seen["badge"] == "DELAYED"

    def test_a_raising_badge_resolver_is_ignored(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(_source: str) -> str:
            raise RuntimeError("badge source unavailable")

        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"EURINR": _candles()},
            sources=("forex",),
            badge_resolver=boom,
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 1

    def test_a_bad_candle_payload_is_skipped(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"BTC": [{"open": 1, "close": 1}]},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 0

    def test_an_empty_candle_list_is_skipped(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"BTC": []},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 0
        assert worker.snapshot()["last_candle_ts"] == {}

    def test_an_evaluation_failure_is_survived(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(_source, _symbol, _frame, session=None, badge=None):
            raise ValueError("indicator blew up")

        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", boom)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"BTC": _candles()},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 0

    def test_a_none_alert_is_skipped(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", lambda *_a, **_k: None)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"BTC": _candles()},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 0

    def test_a_store_write_failure_is_survived(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(record_error=True),
            fetcher=lambda _source: {"BTC": _candles()},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 0

    def test_a_prune_failure_is_survived(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(prune_error=True),
            fetcher=lambda _source: {"BTC": _candles()},
            sources=("crypto_showcase",),
        )
        moment = pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")
        assert worker.step(now=moment) == 1
        assert worker.snapshot()["last_poll_ts"] == moment.isoformat()

    def test_the_worker_prunes_to_the_two_day_retention(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {"BTC": _candles()},
            sources=("crypto_showcase",),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 1
        assert worker.store.pruned == [SOURCE_ALERT_RETENTION_DAYS]

    def test_the_notify_callback_fires_only_for_opted_in_sources(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("kite_alerts.ui.alert_worker.evaluate_frame", _alert)
        notified: list[str] = []
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda source: {"BTC": _candles()},
            sources=("forex", "crypto_showcase"),
            notify_sources=("crypto_showcase",),
            on_notify=lambda alert: notified.append(alert.source_id),
        )
        assert worker.step(now=pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")) == 2
        assert notified == ["crypto_showcase"]

    def test_step_uses_the_injected_clock_when_now_is_omitted(self, tmp_path) -> None:
        moment = pd.Timestamp("2026-11-29 11:00", tz="Asia/Kolkata")
        worker = SourceAlertWorker(
            store=_FakeStore(),
            fetcher=lambda _source: {},
            sources=("crypto_showcase",),
            clock=lambda: moment,
        )
        assert worker.step() == 0
        assert worker.snapshot()["last_poll_ts"] == moment.isoformat()

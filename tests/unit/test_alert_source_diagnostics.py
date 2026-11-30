"""Phase 5: the dashboard can explain which source is really serving alerts.

``GET /api/alerts/diagnostics`` already says *why* a surface is empty. Phase 5
adds the runtime (session-only) opt-in, the source that will actually serve a
requested lane, and the last candle each serving source produced. A new
``GET /api/alerts/sources`` exposes the persisted and runtime opt-ins plus the
worker's last poll, so the owner no longer has to guess.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from kite_alerts.core.clock import IST
from kite_alerts.ui.app import UiContext, build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient


def _candles(count: int = 3, start: str = "2026-11-30 09:15") -> list[dict[str, object]]:
    idx = pd.date_range(start, periods=count, freq="min", tz=IST)
    return [
        {
            "time": int(ts.timestamp()),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1,
        }
        for ts in idx
    ]


def _context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sources: str = "") -> UiContext:
    if sources:
        monkeypatch.setenv("KITE_ALERTS_ALERT_SOURCES", sources)
    else:
        monkeypatch.delenv("KITE_ALERTS_ALERT_SOURCES", raising=False)
    return build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")


def _get(context: UiContext, path: str) -> dict[str, Any]:
    """Read a route *without* lifespan, so no real worker thread starts.

    The worker thread would poll immediately with the wall clock and overwrite
    the deterministic ``last_poll_ts`` these tests pin.
    """
    client = DashboardClient(create_app(context), base_url=BASE_URL)
    try:
        return client.get(path).json()
    finally:
        client.close()


class TestWorkerSnapshot:
    def test_snapshot_is_empty_before_the_first_poll(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "crypto_showcase")
        assert context.source_alert_worker is not None
        snap = context.source_alert_worker.snapshot()
        assert snap["last_poll_ts"] is None
        assert snap["last_candle_ts"] == {}

    def test_snapshot_records_the_poll_and_the_latest_candle(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "crypto_showcase")
        worker = context.source_alert_worker
        assert worker is not None
        worker.fetcher = lambda _source: {"BTC": _candles(count=4)}
        moment = pd.Timestamp("2026-11-30 10:05", tz=IST)

        worker.step(now=moment)
        snap = worker.snapshot()
        assert snap["last_poll_ts"] == moment.isoformat()
        assert snap["last_candle_ts"] == {
            "crypto_showcase": pd.Timestamp("2026-11-30 09:18", tz=IST).isoformat()
        }

    def test_an_unchanged_candle_keeps_the_previous_stamp(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "crypto_showcase")
        worker = context.source_alert_worker
        assert worker is not None
        worker.fetcher = lambda _source: {"BTC": _candles(count=4)}
        first = pd.Timestamp("2026-11-30 10:05", tz=IST)
        worker.step(now=first)
        assert worker.step(now=first + pd.Timedelta(minutes=1)) == 0
        snap = worker.snapshot()
        assert snap["last_poll_ts"] == (first + pd.Timedelta(minutes=1)).isoformat()
        assert (
            snap["last_candle_ts"]["crypto_showcase"]
            == pd.Timestamp("2026-11-30 09:18", tz=IST).isoformat()
        )


class TestSourcesEndpoint:
    def test_reports_persisted_and_runtime_opt_ins_separately(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "crypto_showcase")
        context.runtime_alert_sources.add("forex")
        context._configure_source_worker(start=False)
        worker = context.source_alert_worker
        assert worker is not None
        worker.fetcher = lambda source: (
            {"BTC": _candles(count=2)} if source == "crypto_showcase" else {}
        )
        moment = pd.Timestamp("2026-11-30 10:05", tz=IST)
        worker.step(now=moment)

        body = _get(context, "/api/alerts/sources")

        assert body["persisted"] == ["crypto_showcase"]
        assert body["runtime"] == ["forex"]
        assert body["active"] == ["crypto_showcase", "forex"]
        assert body["worker_active"] is True
        assert body["last_poll_ts"] == moment.isoformat()
        assert body["last_candle_ts"] == {
            "crypto_showcase": pd.Timestamp("2026-11-30 09:16", tz=IST).isoformat()
        }

    def test_without_any_opt_in_the_worker_is_inactive(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch)
        body = _get(context, "/api/alerts/sources")
        assert body["persisted"] == []
        assert body["runtime"] == []
        assert body["active"] == []
        assert body["worker_active"] is False
        assert body["last_poll_ts"] is None
        assert body["last_candle_ts"] == {}

    def test_resolved_source_shows_the_nse_live_fallback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "nse_live")
        body = _get(context, "/api/alerts/sources")
        assert body["active"] == ["nse_live"]
        assert body["resolved"] == {"nse_live": "nse_delayed"}


class TestDiagnosticsRuntimeTruth:
    def test_runtime_sources_are_listed_and_data_source_is_resolved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch)
        context.runtime_alert_sources.update({"nse_live", "forex"})
        context._configure_source_worker(start=False)

        data = _get(context, "/api/alerts/diagnostics")

        assert data["sources_active"] == ["forex", "nse_live"]
        assert data["runtime_alert_sources"] == ["forex", "nse_live"]
        assert data["source_worker_active"] is True
        assert data["data_source"] == {"nse_live": "nse_delayed", "forex": "forex"}
        assert data["last_poll_ts"] is None
        assert data["last_candle_ts"] == {}

    def test_an_active_worker_no_longer_claims_no_source_is_opted_in(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch)
        context.runtime_alert_sources.add("crypto_showcase")
        context._configure_source_worker(start=False)

        data = _get(context, "/api/alerts/diagnostics")

        assert not any("No chart alert source" in reason for reason in data["reasons"])

    def test_a_genuinely_idle_context_still_explains_the_empty_feed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch)
        data = _get(context, "/api/alerts/diagnostics")
        assert any("chart alert source" in reason for reason in data["reasons"])

    def test_last_candle_ts_is_reported_per_serving_source(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = _context(tmp_path, monkeypatch, "crypto_showcase")
        worker = context.source_alert_worker
        assert worker is not None
        worker.fetcher = lambda source: (
            {"BTC": _candles(count=2)} if source == "crypto_showcase" else {}
        )
        moment = pd.Timestamp("2026-11-30 10:05", tz=IST)
        worker.step(now=moment)

        data = _get(context, "/api/alerts/diagnostics")

        assert data["last_poll_ts"] == moment.isoformat()
        assert data["last_candle_ts"] == {
            "crypto_showcase": pd.Timestamp("2026-11-30 09:16", tz=IST).isoformat()
        }

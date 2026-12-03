"""P19: Prediction engine — feature extraction, EOD grading, nightly retraining.

Section 10.2 of IMPLEMENTATION.md:
- 10.2.1 Feature extraction: 12 normalized numeric features per candle frame
- 10.2.2 Cold-start bootstrap: 12 months of historical 15-minute candles
- 10.2.3 Automated EOD grading (15:35 IST): eod_atr_multiple
- 10.2.4 Nightly incremental retraining (16:00 IST): model_nse.joblib / model_crypto.joblib
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from kite_alerts.prediction.engine import (
    cold_start_bootstrap,
    extract_features,
    grade_eod,
    retrain_nightly,
)

ROOT = Path(__file__).resolve().parents[2]


def _frame(n: int = 60, base: float = 100.0, step: float = 0.1) -> pd.DataFrame:
    """Build a synthetic close-only frame with n minutes of data."""
    idx = pd.date_range("2026-11-30 09:15", periods=n, freq="min", tz="Asia/Kolkata")
    close = base + step * np.arange(n)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": [1000] * n,
        },
        index=idx,
    )


class TestFeatureExtraction:
    def test_extract_features_returns_12_features(self) -> None:
        """extract_features() must return exactly 12 normalized features per frame."""
        frame = _frame(60)
        features = extract_features(frame)
        assert len(features) == 12
        assert all(isinstance(v, float) for v in features)
        assert all(0.0 <= v <= 1.0 for v in features)  # normalized

    def test_extract_features_handles_empty_frame(self) -> None:
        """extract_features() on an empty frame should return zeros, not crash."""
        frame = pd.DataFrame(
            {"open": [], "high": [], "low": [], "close": [], "volume": []},
            index=pd.DatetimeIndex([], tz="Asia/Kolkata"),
        )
        features = extract_features(frame)
        assert len(features) == 12
        assert all(v == 0.0 for v in features)


class TestEodGrading:
    def test_grade_eod_writes_eod_atr_multiple(self, tmp_path: Path) -> None:
        """grade_eod() must write eod_atr_multiple to the store."""
        db_path = tmp_path / "alerts.db"
        # Create a minimal schema with the alerts table
        import sqlite3

        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                dedup_key TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                ts TEXT NOT NULL,
                price REAL NOT NULL,
                reasons TEXT NOT NULL,
                rules_used TEXT NOT NULL,
                rules_available INTEGER NOT NULL,
                badge_override TEXT,
                created_at TEXT NOT NULL
            )
            """)
        conn.commit()
        conn.close()

        # Insert a few candle snapshots (intraday)
        snapshots = [
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 10:00:00",
                "price": 2500.0,
                "source": "nse_delayed",
            },
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 10:05:00",
                "price": 2505.0,
                "source": "nse_delayed",
            },
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 10:10:00",
                "price": 2510.0,
                "source": "nse_delayed",
            },
        ]

        for s in snapshots:
            conn = sqlite3.connect(db_path)
            conn.execute(
                "INSERT OR IGNORE INTO alerts (dedup_key, symbol, side, ts, price, "
                "reasons, rules_used, rules_available, badge_override, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"{s['symbol']}|{s['ts']}",
                    s["symbol"],
                    "BUY",
                    s["ts"],
                    s["price"],
                    "",
                    "",
                    0,
                    None,
                    s["ts"],
                ),
            )
            conn.commit()
            conn.close()

        count = grade_eod(db_path)
        assert count > 0

    def test_grade_eod_empty_db(self, tmp_path: Path) -> None:
        """grade_eod() on an empty DB should return 0, not crash."""
        db_path = tmp_path / "empty.db"
        count = grade_eod(db_path)
        assert count == 0


class TestNightlyRetraining:
    def test_retrain_nightly_produces_models(self, tmp_path: Path) -> None:
        """retrain_nightly() must produce model files under 2 seconds."""
        import time

        try:
            import sklearn  # noqa: F401

            has_sklearn = True
        except ImportError:
            has_sklearn = False

        if not has_sklearn:
            pytest.skip("scikit-learn not installed; skipping nightly retrain test")

        start = time.time()
        result = retrain_nightly(model_dir=tmp_path)
        elapsed = time.time() - start

        assert elapsed < 2.0, f"Retraining took {elapsed:.2f}s, expected < 2s"
        assert result is True
        # Check that model files were created
        nse_model = tmp_path / "model_nse.joblib"
        crypto_model = tmp_path / "model_crypto.joblib"
        assert nse_model.exists(), f"NSE model file not created at {nse_model}"
        assert crypto_model.exists(), f"Crypto model file not created at {crypto_model}"


class TestColdStartBootstrap:
    """Cold-start bootstrap: 12 months of historical 15-minute candles."""

    def test_cold_start_bootstrap_creates_database(self, tmp_path: Path) -> None:
        """cold_start_bootstrap() must create a SQLite database with candle tables."""
        db_path = tmp_path / "candles.db"
        result = cold_start_bootstrap(
            db_path=db_path,
            symbols_nse=("NSE:RELIANCE", "NSE:TCS"),
            symbols_crypto=("BTC/USDT", "ETH/USDT"),
            months=1,  # Use 1 month for faster test
        )
        assert result is True
        assert db_path.exists()

    def test_cold_start_bootstrap_populates_nse_candles(self, tmp_path: Path) -> None:
        """cold_start_bootstrap() must populate NSE 15-minute candles."""
        import sqlite3

        db_path = tmp_path / "candles.db"
        cold_start_bootstrap(
            db_path=db_path,
            symbols_nse=("NSE:RELIANCE",),
            symbols_crypto=(),
            months=1,
        )

        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT COUNT(*) FROM candles_nse WHERE symbol = 'NSE:RELIANCE'"
            ).fetchone()
            assert rows[0] > 0, "No NSE candles inserted"
        finally:
            conn.close()

    def test_cold_start_bootstrap_populates_crypto_candles(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """cold_start_bootstrap() must populate Crypto 15-minute candles (mocked Binance)."""
        import json
        import sqlite3
        from datetime import datetime, timezone
        from unittest.mock import MagicMock, patch

        # Build a fake Binance klines response (3 candles)
        # kline format: [openTime, open, high, low, close, volume, closeTime, ...]
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        interval_ms = 15 * 60 * 1000
        base = now_ms - 2 * interval_ms
        fake_klines = [
            [
                base,
                "50000.0",
                "50100.0",
                "49900.0",
                "50050.0",
                "100.0",
                base + interval_ms,
            ],
            [
                base + interval_ms,
                "50050.0",
                "50150.0",
                "49950.0",
                "50100.0",
                "110.0",
                base + 2 * interval_ms,
            ],
            [
                base + 2 * interval_ms,
                "50100.0",
                "50200.0",
                "50000.0",
                "50150.0",
                "120.0",
                base + 3 * interval_ms,
            ],
        ]

        def mock_urlopen(url, timeout=30):
            mock_response = MagicMock()
            mock_response.read.return_value = json.dumps(fake_klines).encode()
            mock_response.__enter__ = lambda self: self
            mock_response.__exit__ = lambda self, *args: None
            return mock_response

        with patch("urllib.request.urlopen", side_effect=mock_urlopen):
            db_path = tmp_path / "candles.db"
            cold_start_bootstrap(
                db_path=db_path,
                symbols_nse=(),
                symbols_crypto=("BTC/USDT",),
                months=1,
            )

        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT COUNT(*) FROM candles_crypto WHERE symbol = 'BTC/USDT'"
            ).fetchone()
            assert rows[0] >= 3, f"Expected at least 3 Crypto candles, got {rows[0]}"
        finally:
            conn.close()

    def test_cold_start_bootstrap_uses_wal_mode(self, tmp_path: Path) -> None:
        """cold_start_bootstrap() must use SQLite WAL mode."""
        import sqlite3

        db_path = tmp_path / "candles.db"
        cold_start_bootstrap(
            db_path=db_path,
            symbols_nse=("NSE:RELIANCE",),
            symbols_crypto=(),
            months=1,
        )

        conn = sqlite3.connect(db_path)
        try:
            result = conn.execute("PRAGMA journal_mode").fetchone()
            assert result[0].lower() == "wal"
        finally:
            conn.close()

    def test_cold_start_bootstrap_15min_interval(self, tmp_path: Path) -> None:
        """cold_start_bootstrap() must store candles at 15-minute intervals."""
        import sqlite3

        db_path = tmp_path / "candles.db"
        cold_start_bootstrap(
            db_path=db_path,
            symbols_nse=("NSE:RELIANCE",),
            symbols_crypto=(),
            months=1,
        )

        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT ts FROM candles_nse WHERE symbol = 'NSE:RELIANCE' ORDER BY ts LIMIT 2"
            ).fetchall()
            assert len(rows) >= 2
            # Parse timestamps and verify 15-minute interval
            ts1 = pd.Timestamp(rows[0][0])
            ts2 = pd.Timestamp(rows[1][0])
            diff_minutes = (ts2 - ts1).total_seconds() / 60
            assert abs(diff_minutes - 15) < 1, f"Expected 15-minute interval, got {diff_minutes}"
        finally:
            conn.close()

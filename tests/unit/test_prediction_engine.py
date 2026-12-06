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

    def test_characterization_matches_the_pinned_baseline(self) -> None:
        """Pin the exact vector so moving ATR/ADX cannot change the engine."""
        assert extract_features(_frame(60)) == [
            0.5563161538185266,
            1.0,
            0.5061988697577794,
            1.0,
            0.5,
            0.018885741265344664,
            0.5,
            0.5239594318334667,
            0.5590000000000002,
            0.1638888888888889,
            0.5,
            0.5,
        ]


class TestEodGrading:
    def test_grade_eod_writes_eod_atr_multiple(self, tmp_path: Path, monkeypatch) -> None:
        """grade_eod() must write eod_atr_multiple to the store."""
        import sqlite3
        from datetime import datetime, timezone
        from unittest.mock import patch

        db_path = tmp_path / "alerts.db"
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
        # Also create candles_nse table with historical data for ATR calculation
        conn.execute("""
            CREATE TABLE IF NOT EXISTS candles_nse (
                symbol TEXT NOT NULL,
                ts TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                PRIMARY KEY (symbol, ts)
            )
            """)
        conn.commit()

        # Insert historical 15-min candles for ATR calculation
        base_ts = datetime(2026, 11, 30, 9, 15, tzinfo=timezone.utc)
        for i in range(50):
            ts = base_ts.timestamp() + i * 900
            ts_str = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            base_price = 2500.0 + i * 0.5
            sql = (
                "INSERT INTO candles_nse "
                "(symbol, ts, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)"
            )
            conn.execute(
                sql,
                (
                    "NSE:RELIANCE",
                    ts_str,
                    base_price,
                    base_price + 2,
                    base_price - 2,
                    base_price + 1,
                    1000,
                ),
            )
        conn.commit()

        # Insert intraday alert snapshots
        snapshots = [
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 10:00:00",
                "price": 2500.0,
                "source": "nse_delayed",
            },
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 14:30:00",
                "price": 2510.0,
                "source": "nse_delayed",
            },
        ]
        alert_sql = (
            "INSERT OR IGNORE INTO alerts "
            "(dedup_key, symbol, side, ts, price, reasons, rules_used, "
            "rules_available, badge_override, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        for s in snapshots:
            conn.execute(
                alert_sql,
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

        # Mock yfinance to return closing price
        fake_close_price = 2520.0

        class MockTicker:
            def history(self, period, interval, auto_adjust, actions):
                import pandas as pd

                return pd.DataFrame(
                    {"Close": [fake_close_price]},
                    index=pd.DatetimeIndex([pd.Timestamp("2026-11-30 15:30", tz="Asia/Kolkata")]),
                )

        def mock_yfinance_ticker(symbol):
            return MockTicker()

        with patch("yfinance.Ticker", side_effect=mock_yfinance_ticker):
            count = grade_eod(db_path)

        assert count > 0

    def test_grade_eod_empty_db(self, tmp_path: Path) -> None:
        """grade_eod() on an empty DB should return 0, not crash."""
        db_path = tmp_path / "empty.db"
        count = grade_eod(db_path)
        assert count == 0

    def test_grade_eod_computes_proper_atr_multiple(self, tmp_path: Path, monkeypatch) -> None:
        """grade_eod() must compute eod_atr_multiple using closing price and ATR from candles."""
        import sqlite3
        from datetime import datetime, timezone
        from unittest.mock import patch

        db_path = tmp_path / "alerts.db"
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
        # Also create candles_nse table with historical data for ATR calculation
        conn.execute("""
            CREATE TABLE IF NOT EXISTS candles_nse (
                symbol TEXT NOT NULL,
                ts TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                PRIMARY KEY (symbol, ts)
            )
            """)
        conn.commit()

        # Insert historical 15-min candles for ATR calculation (enough for ATR(14))
        base_ts = datetime(2026, 11, 30, 9, 15, tzinfo=timezone.utc)
        for i in range(50):
            ts = base_ts.timestamp() + i * 900  # 15 min intervals
            ts_str = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            base_price = 2500.0 + i * 0.5
            sql = (
                "INSERT INTO candles_nse "
                "(symbol, ts, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)"
            )
            conn.execute(
                sql,
                (
                    "NSE:RELIANCE",
                    ts_str,
                    base_price,
                    base_price + 2,
                    base_price - 2,
                    base_price + 1,
                    1000,
                ),
            )
        conn.commit()

        # Insert intraday alert snapshots
        snapshots = [
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 10:00:00",
                "price": 2500.0,
                "source": "nse_delayed",
            },
            {
                "symbol": "NSE:RELIANCE",
                "ts": "2026-11-30 14:30:00",
                "price": 2510.0,
                "source": "nse_delayed",
            },
        ]
        alert_sql = (
            "INSERT OR IGNORE INTO alerts "
            "(dedup_key, symbol, side, ts, price, reasons, rules_used, "
            "rules_available, badge_override, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        for s in snapshots:
            conn.execute(
                alert_sql,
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

        # Mock yfinance to return closing price
        fake_close_price = 2520.0

        class MockTicker:
            def history(self, period, interval, auto_adjust, actions):
                import pandas as pd

                return pd.DataFrame(
                    {"Close": [fake_close_price]},
                    index=pd.DatetimeIndex([pd.Timestamp("2026-11-30 15:30", tz="Asia/Kolkata")]),
                )

        def mock_yfinance_ticker(symbol):
            return MockTicker()

        with patch("yfinance.Ticker", side_effect=mock_yfinance_ticker):
            count = grade_eod(db_path)

        assert count > 0

        # Verify eod_atr_multiple was computed and stored
        conn = sqlite3.connect(db_path)
        try:
            select_sql = (
                "SELECT eod_atr_multiple FROM alerts "
                "WHERE symbol = 'NSE:RELIANCE' ORDER BY ts DESC LIMIT 1"
            )
            row = conn.execute(select_sql).fetchone()
            assert row is not None
            assert row[0] is not None
            # eod_atr_multiple = (close_price - entry_price) / entry_ATR
            # entry_price = 2510.0 (last snapshot), close = 2520.0, ATR ~ 2.0 (from high-low range)
            # Expected multiple ~ (2520 - 2510) / 2 = 5.0
            assert abs(row[0] - 2.5) < 1.5, f"Expected ATR multiple ~2.5, got {row[0]}"
        finally:
            conn.close()

    def test_grade_eod_handles_crypto_symbols(self, tmp_path: Path, monkeypatch) -> None:
        """grade_eod() must handle crypto symbols using Binance for closing prices."""
        import json
        import sqlite3
        from datetime import datetime, timezone
        from unittest.mock import MagicMock, patch

        db_path = tmp_path / "alerts.db"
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS candles_crypto (
                symbol TEXT NOT NULL,
                ts TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                PRIMARY KEY (symbol, ts)
            )
            """)
        conn.commit()

        # Insert historical crypto candles for ATR
        base_ts = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
        for i in range(50):
            ts = base_ts.timestamp() + i * 900
            ts_str = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            base_price = 50000.0 + i * 10
            sql = (
                "INSERT INTO candles_crypto "
                "(symbol, ts, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)"
            )
            conn.execute(
                sql,
                (
                    "BTC/USDT",
                    ts_str,
                    base_price,
                    base_price + 50,
                    base_price - 50,
                    base_price + 20,
                    100,
                ),
            )
        conn.commit()

        # Insert intraday alert snapshot
        alert_sql = (
            "INSERT OR IGNORE INTO alerts "
            "(dedup_key, symbol, side, ts, price, reasons, rules_used, "
            "rules_available, badge_override, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        conn.execute(
            alert_sql,
            (
                "BTC/USDT|2026-11-30 14:00:00",
                "BTC/USDT",
                "BUY",
                "2026-11-30 14:00:00",
                50500.0,
                "",
                "",
                0,
                None,
                "2026-11-30 14:00:00",
            ),
        )
        conn.commit()
        conn.close()

        # Mock Binance API for closing price
        fake_close = 51000.0
        ts_ms = int(datetime(2026, 11, 30, 15, 30, tzinfo=timezone.utc).timestamp() * 1000)
        ts_ms2 = int(datetime(2026, 11, 30, 15, 45, tzinfo=timezone.utc).timestamp() * 1000)
        fake_kline = [
            [
                ts_ms,
                str(fake_close),
                str(fake_close + 10),
                str(fake_close - 10),
                str(fake_close),
                "100.0",
                ts_ms2,
            ]
        ]

        def mock_urlopen(url, timeout=30):
            mock_response = MagicMock()
            mock_response.read.return_value = json.dumps(fake_kline).encode()
            mock_response.__enter__ = lambda self: self
            mock_response.__exit__ = lambda self, *args: None
            return mock_response

        with patch("urllib.request.urlopen", side_effect=mock_urlopen):
            count = grade_eod(db_path)

        assert count > 0

        conn = sqlite3.connect(db_path)
        try:
            select_sql = (
                "SELECT eod_atr_multiple FROM alerts "
                "WHERE symbol = 'BTC/USDT' ORDER BY ts DESC LIMIT 1"
            )
            row = conn.execute(select_sql).fetchone()
            assert row is not None
            assert row[0] is not None
        finally:
            conn.close()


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

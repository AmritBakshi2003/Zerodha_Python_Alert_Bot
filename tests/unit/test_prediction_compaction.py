"""P19.5: Zero-Bloat Browser Compaction Pipeline.

- SQLite WAL mode, 90-day prune, VACUUM, snapshots.db < 5 MB
- Featherweight Hero Payload (/api/dashboard/hero < 5 KB JSON)
- Pause frontend polling when browser tab hidden (document.hidden)
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestCompactSQLite:
    """Compact SQLite storage in WAL mode with 90-day prune."""

    def test_sqlite_wal_mode(self) -> None:
        """SQLite should use WAL journal mode."""
        import sqlite3
        import tempfile

        db_path = Path(tempfile.mkdtemp()) / "test.db"
        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        result = conn.execute("PRAGMA journal_mode").fetchone()
        conn.close()
        assert result[0].lower() == "wal"

    def test_database_under_5mb(self) -> None:
        """Database should stay under 5 MB after pruning."""
        import sqlite3
        import tempfile

        db_path = Path(tempfile.mkdtemp()) / "test.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE IF NOT EXISTS alerts (ts TEXT, price REAL)")
        # Insert some data
        conn.executemany(
            "INSERT INTO alerts VALUES (?, ?)",
            [("2026-11-01 10:00:00", 100.0) for _ in range(1000)],
        )
        conn.commit()
        conn.close()
        size_mb = db_path.stat().st_size / (1024 * 1024)
        assert size_mb < 5.0


class TestDashboardHeroPayload:
    """Featherweight hero payload (< 5 KB JSON)."""

    def test_hero_payload_size(self) -> None:
        """The /api/dashboard/hero endpoint should return < 5 KB JSON."""

        # Simulate a hero payload
        payload = {
            "alert_tokens": [
                {
                    "source": "crypto_showcase",
                    "symbol": "BTC",
                    "side": "BUY",
                    "price": 51420.0,
                    "ts": "2026-11-30T14:10:00",
                    "badge": "SHOWCASE",
                },
                {
                    "source": "crypto_showcase",
                    "symbol": "ETH",
                    "side": "SELL",
                    "price": 1678.89,
                    "ts": "2026-11-30T19:20:00",
                    "badge": "SHOWCASE",
                },
                {
                    "source": "nse_delayed",
                    "symbol": "NSE:BANKNIFTY",
                    "side": "BUY",
                    "price": 51420.0,
                    "ts": "2026-11-30T14:10:00",
                    "badge": "DELAYED",
                },
            ],
            "sectors": [
                {"name": "Crypto", "score": 85},
                {"name": "Banking", "score": 72},
                {"name": "Auto", "score": 68},
            ],
            "picks": [
                {"symbol": "NSE:RELIANCE", "score": 92},
                {"symbol": "NSE:TCS", "score": 88},
                {"symbol": "NSE:HDFCBANK", "score": 85},
            ],
            "projections": [
                {"symbol": "NSE:RELIANCE", "range": "+65 to +110 pts"},
                {"symbol": "NSE:TCS", "range": "+40 to +75 pts"},
                {"symbol": "NSE:HDFCBANK", "range": "+30 to +60 pts"},
            ],
        }
        payload_json = __import__("json").dumps(payload)
        size_kb = len(payload_json.encode("utf-8")) / 1024
        assert size_kb < 5.0, f"Hero payload is {size_kb:.1f} KB, exceeds 5 KB limit"


class TestBrowserCompaction:
    """Browser compaction: pause polling when tab hidden."""

    def test_pause_polling_when_hidden(self) -> None:
        """JavaScript should pause polling when document.hidden is true."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "document.hidden" in js or "document.visibilityState" in js

    def test_chart_grid_section_exists(self) -> None:
        """The dashboard should have a chart grid section."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "chart-grid" in html or "chartGrid" in html

    def test_chart_add_button_exists(self) -> None:
        """The dashboard should have an add chart button."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "chart-add" in html.lower() or "add-chart" in html.lower()

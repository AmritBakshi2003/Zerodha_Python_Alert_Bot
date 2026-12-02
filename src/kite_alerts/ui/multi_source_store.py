"""SQLite store for labelled, informational chart alerts.

Separate from the bot's ``alerts`` table: these rows are display-only, always
carry a source/badge/market label, are scoped per source for dedup, reset their
"today" view at IST midnight and are pruned to the retention window: the current
IST day plus the previous one.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Final

import pandas as pd

from ..core.clock import IST, to_ist_ts
from .multi_source_alerts import SourceAlert

#: Retention window for labelled alerts: the current IST day plus the previous
#: one; anything older is deleted. 24/7 markets (crypto) can emit many alerts a
#: day, so the window is two calendar days, not a week.
SOURCE_ALERT_RETENTION_DAYS: Final[int] = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ui_alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key   TEXT NOT NULL UNIQUE,
    source      TEXT NOT NULL,
    badge       TEXT NOT NULL,
    market      TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL,
    ts          TEXT NOT NULL,
    day         TEXT NOT NULL,
    price       REAL NOT NULL,
    reasons     TEXT NOT NULL,
    message     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    cleared     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ui_alerts_day ON ui_alerts(day DESC, ts DESC);
CREATE INDEX IF NOT EXISTS idx_ui_alerts_symbol ON ui_alerts(source, symbol, ts DESC);
CREATE INDEX IF NOT EXISTS idx_ui_alerts_cleared ON ui_alerts(cleared, day DESC, ts DESC);
"""


class MultiSourceAlertStore:
    """Thread-safe, bounded-history store for labelled chart alerts."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_SCHEMA)
            # Migration: add 'cleared' column if missing (for existing databases)
            try:
                self._conn.execute(
                    "ALTER TABLE ui_alerts ADD COLUMN cleared INTEGER NOT NULL DEFAULT 0"
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_ui_alerts_cleared "
                    "ON ui_alerts(cleared, day DESC, ts DESC)"
                )
                self._conn.commit()
            except sqlite3.OperationalError:
                pass  # column already exists
            self._conn.commit()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["reasons"] = json.loads(result["reasons"] or "[]")
        return result

    def record(self, alert: SourceAlert) -> bool:
        """Insert one labelled alert; False means this source already fired it."""
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO ui_alerts
                    (dedup_key, source, badge, market, symbol, side, ts, day,
                     price, reasons, message, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert.dedup_key,
                    alert.source_id,
                    alert.badge,
                    alert.market,
                    alert.symbol,
                    alert.side.value,
                    alert.ts.isoformat(),
                    alert.day,
                    float(alert.price),
                    json.dumps(list(alert.reasons)),
                    alert.as_dict()["message"],
                    pd.Timestamp.now(tz=alert.ts.tz).isoformat(),
                ),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def recent(
        self,
        *,
        limit: int = 20,
        source: str | None = None,
        symbol: str | None = None,
        day: str | None = None,
        include_cleared: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if not include_cleared:
            clauses.append("cleared = 0")
        if source:
            clauses.append("source = ?")
            values.append(source)
        if symbol:
            clauses.append("symbol = ?")
            values.append(symbol)
        if day:
            clauses.append("day = ?")
            values.append(day)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(max(1, min(int(limit), 200)))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM ui_alerts {where} ORDER BY ts DESC, id DESC LIMIT ?",
                values,
            ).fetchall()
        return [self._row(row) for row in rows]

    def today(self, *, limit: int = 8) -> list[dict[str, Any]]:
        """The current IST day's alerts, latest first, as market context (excludes cleared)."""
        day = pd.Timestamp.now(tz=IST).strftime("%Y-%m-%d")
        return self.recent(limit=limit, day=day)

    def chart_alerts(self, source: str, symbol: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """Chart markers for one source/symbol, oldest first for plotting (excludes cleared)."""
        rows = self.recent(limit=limit, source=source, symbol=symbol)
        return list(reversed(rows))

    def all_recent(
        self,
        *,
        limit: int = 200,
        source: str | None = None,
        symbol: str | None = None,
        day: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return recent alerts INCLUDING cleared items (for Alert page history)."""
        return self.recent(limit=limit, source=source, symbol=symbol, day=day, include_cleared=True)

    def prune(
        self, *, days: int = SOURCE_ALERT_RETENTION_DAYS, now: pd.Timestamp | None = None
    ) -> int:
        """Delete alerts older than ``days`` IST days; returns the row count."""
        moment = to_ist_ts(now) if now is not None else pd.Timestamp.now(tz=IST)
        cutoff = (moment - pd.Timedelta(days=int(days))).strftime("%Y-%m-%d")
        with self._lock:
            cursor = self._conn.execute("DELETE FROM ui_alerts WHERE day < ?", (cutoff,))
            self._conn.commit()
            return int(cursor.rowcount)

    def clear_all(self) -> int:
        """Delete all alerts from the store. Returns the number of rows deleted."""
        with self._lock:
            cursor = self._conn.execute("DELETE FROM ui_alerts")
            self._conn.commit()
            return int(cursor.rowcount)

    def clear(
        self,
        *,
        source: str | None = None,
        symbol: str | None = None,
        side: str | None = None,
    ) -> int:
        """Soft-delete (mark as cleared) alerts matching the given filters.
        Returns the number of rows marked as cleared.
        """
        clauses: list[str] = []
        values: list[Any] = []
        if source:
            clauses.append("source = ?")
            values.append(source)
        if symbol:
            clauses.append("symbol = ?")
            values.append(symbol)
        if side and side.upper() in {"BUY", "SELL"}:
            clauses.append("side = ?")
            values.append(side.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            cursor = self._conn.execute(f"UPDATE ui_alerts SET cleared = 1 {where}", values)
            self._conn.commit()
            return int(cursor.rowcount)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

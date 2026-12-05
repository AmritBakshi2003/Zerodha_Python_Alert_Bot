"""SQLite store for labelled news items and live-editable keyword rules."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pandas as pd

from .window import month_start, within_month

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_items (
    guid             TEXT PRIMARY KEY,
    source           TEXT NOT NULL,
    region           TEXT NOT NULL,
    title            TEXT NOT NULL,
    link             TEXT NOT NULL,
    published_at     TEXT NOT NULL,
    matched_keywords TEXT NOT NULL,
    matched_tickers  TEXT NOT NULL,
    sentiment        TEXT NOT NULL,
    badge            TEXT NOT NULL DEFAULT 'LOW',
    tier             INTEGER NOT NULL,
    score            INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_region_time ON news_items(region, published_at DESC);

CREATE TABLE IF NOT EXISTS news_keywords (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword  TEXT NOT NULL,
    ticker   TEXT NOT NULL DEFAULT '',
    enabled  INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS news_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class NewsStore:
    """Thread-safe, bounded-history store for display-only news signals."""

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
            # Old databases predate the trust badge. CREATE TABLE IF NOT EXISTS
            # will not add a column, so migrate in place and backfill from the
            # score the worker already stored.
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(news_items)")}
            if "badge" not in columns:
                self._conn.execute(
                    "ALTER TABLE news_items ADD COLUMN badge TEXT NOT NULL DEFAULT 'LOW'"
                )
                self._conn.execute(
                    "UPDATE news_items SET badge = CASE "
                    "WHEN score >= 90 THEN 'VERIFIED' WHEN score >= 60 THEN 'MEDIUM' "
                    "ELSE 'LOW' END"
                )
            self._conn.commit()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        for key in ("matched_keywords", "matched_tickers"):
            result[key] = json.loads(result.get(key) or "[]")
        if "enabled" in result:
            result["enabled"] = bool(result["enabled"])
        return result

    def add(self, item: dict[str, Any]) -> bool:
        """Insert one news item; False when its GUID was already stored."""
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO news_items
                    (guid, source, region, title, link, published_at,
                     matched_keywords, matched_tickers, sentiment, badge, tier, score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(item["guid"]),
                    str(item.get("source", "")),
                    str(item.get("region", "india")),
                    str(item.get("title", "")),
                    str(item.get("link", "")),
                    str(item.get("published_at", "")),
                    json.dumps(list(item.get("matched_keywords") or [])),
                    json.dumps(list(item.get("matched_tickers") or [])),
                    str(item.get("sentiment", "NEUTRAL")),
                    str(item.get("badge", "LOW")),
                    int(item.get("tier", 3)),
                    int(item.get("score", 35)),
                ),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def recent(
        self,
        *,
        region: str | None = None,
        limit: int = 20,
        offset: int = 0,
        now: str | pd.Timestamp | None = None,
    ) -> list[dict[str, Any]]:
        where = "WHERE published_at >= ?"
        values: list[Any] = [month_start(now)]
        if region:
            where += " AND region = ?"
            values.append(region)
        values.append(max(1, min(int(limit), 200)))
        values.append(max(0, int(offset)))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM news_items {where} ORDER BY published_at DESC LIMIT ? OFFSET ?",
                values,
            ).fetchall()
        return [self._row(row) for row in rows]

    def count(
        self,
        *,
        region: str | None = None,
        now: str | pd.Timestamp | None = None,
    ) -> int:
        where = "WHERE published_at >= ?"
        values: list[Any] = [month_start(now)]
        if region:
            where += " AND region = ?"
            values.append(region)
        with self._lock:
            row = self._conn.execute(f"SELECT COUNT(*) FROM news_items {where}", values).fetchone()
        return int(row[0]) if row else 0

    def keywords(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM news_keywords ORDER BY id").fetchall()
        return [self._row(row) for row in rows]

    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM news_meta WHERE key = ?", (str(key),)
            ).fetchone()
        return str(row["value"]) if row is not None else None

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO news_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )
            self._conn.commit()

    def add_keyword(self, keyword: str, ticker: str = "") -> dict[str, Any]:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO news_keywords(keyword, ticker, enabled) VALUES (?, ?, 1)",
                (str(keyword).strip(), str(ticker).strip().upper()),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM news_keywords WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return self._row(row)

    def update_keyword(
        self,
        keyword_id: int,
        *,
        keyword: str | None = None,
        ticker: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        current = next((k for k in self.keywords() if k["id"] == int(keyword_id)), None)
        if current is None:
            return None
        fields = {
            "keyword": str(keyword).strip() if keyword is not None else current["keyword"],
            "ticker": str(ticker).strip().upper() if ticker is not None else current["ticker"],
            "enabled": int(bool(enabled)) if enabled is not None else int(current["enabled"]),
        }
        with self._lock:
            self._conn.execute(
                "UPDATE news_keywords SET keyword=?, ticker=?, enabled=? WHERE id=?",
                (fields["keyword"], fields["ticker"], fields["enabled"], int(keyword_id)),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM news_keywords WHERE id = ?", (int(keyword_id),)
            ).fetchone()
        return self._row(row)

    def delete_keyword(self, keyword_id: int) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM news_keywords WHERE id = ?", (int(keyword_id),)
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def prune(self, *, now: str | pd.Timestamp | None = None) -> int:
        """Drop rows earlier than the first of the current IST month."""
        with self._lock:
            rows = self._conn.execute("SELECT guid, published_at FROM news_items").fetchall()
            stale = [
                str(row["guid"]) for row in rows if not within_month(str(row["published_at"]), now)
            ]
            for guid in stale:
                self._conn.execute("DELETE FROM news_items WHERE guid = ?", (guid,))
            self._conn.commit()
            return len(stale)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
        import gc, time
        for _ in range(20):
            gc.collect()
            time.sleep(0.1)

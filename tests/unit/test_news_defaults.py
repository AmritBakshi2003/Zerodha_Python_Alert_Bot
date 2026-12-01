"""N5: a fresh dashboard seeds news keywords and persists trust badges.

The deployed dashboard showed "No matching headlines yet" because the worker
returns early when no keywords exist and nothing preloaded a usable set. Once
headlines do arrive, every card showed ``LOW 35`` because the store dropped the
worker's ``badge`` value. These tests reproduce both failures on the base
commit before the fix.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from kite_alerts.news.sources import FeedSource
from kite_alerts.news.store import NewsStore
from kite_alerts.news.worker import NewsWorker
from kite_alerts.ui.app import build_context

ROOT = Path(__file__).resolve().parents[2]
FEED = FeedSource("et", "Economic Times", "https://example.com/rss", "india", 2)
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>Economic Times</title>
<item><title>RBI keeps policy rates steady amid inflation concerns</title>
<link>https://example.com/rbi</link><guid>https://example.com/rbi</guid>
<pubDate>Mon, 30 Dec 2026 09:15:00 +0530</pubDate></item>
</channel></rss>"""


async def _fake_fetch(url: str) -> str:
    return RSS


def _context(tmp_path: Path):
    return build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")


NOW = "2026-12-30T09:15:00+05:30"


class TestDefaultKeywords:
    def test_fresh_context_preloads_keywords(self, tmp_path: Path) -> None:
        context = _context(tmp_path)
        assert context.news_store is not None
        keywords = context.news_store.keywords()
        assert len(keywords) >= 5
        assert any("rbi" in row["keyword"].lower() for row in keywords)

    def test_defaults_can_be_opted_out(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("KITE_ALERTS_NEWS_DEFAULT_KEYWORDS", "0")
        context = _context(tmp_path)
        assert context.news_store is not None
        assert context.news_store.keywords() == []

    def test_preloaded_keywords_let_worker_store_headlines(self, tmp_path: Path) -> None:
        context = _context(tmp_path)
        store = context.news_store
        assert store is not None
        asyncio.run(
            NewsWorker(
                store=store,
                feeds=(FEED,),
                fetch=_fake_fetch,
                cooldown_seconds=3600,
                clock=lambda: pd.Timestamp("2026-12-30 10:00", tz="Asia/Kolkata"),
            ).step()
        )
        rows = store.recent(now=NOW)
        assert rows, "expected a headline matched by the preloaded keywords"
        assert "rbi" in rows[0]["title"].lower()

    def test_dashboard_note_points_to_the_keyword_editor(self) -> None:
        html = (ROOT / "src" / "kite_alerts" / "ui" / "static" / "index.html").read_text(
            encoding="utf-8"
        )
        note = next(line for line in html.splitlines() if 'id="news-note"' in line)
        assert "Settings" in note


class TestBadgePersistence:
    def test_worker_badge_is_stored(self, tmp_path: Path) -> None:
        store = NewsStore(tmp_path / "news.db")
        added = store.add(
            {
                "guid": "https://example.com/rbi",
                "source": "Economic Times",
                "region": "india",
                "title": "RBI keeps policy rates steady",
                "link": "https://example.com/rbi",
                "published_at": "2026-12-30T09:15:00+05:30",
                "matched_keywords": ["RBI"],
                "matched_tickers": [],
                "sentiment": "NEUTRAL",
                "tier": 2,
                "badge": "MEDIUM",
                "score": 60,
            }
        )
        assert added
        assert store.recent(now=NOW)[0]["badge"] == "MEDIUM"

    def test_existing_database_gains_badge_on_open(self, tmp_path: Path) -> None:
        path = tmp_path / "old.db"
        conn = sqlite3.connect(path)
        conn.execute("""
            CREATE TABLE news_items (
                guid TEXT PRIMARY KEY, source TEXT NOT NULL, region TEXT NOT NULL,
                title TEXT NOT NULL, link TEXT NOT NULL, published_at TEXT NOT NULL,
                matched_keywords TEXT NOT NULL, matched_tickers TEXT NOT NULL,
                sentiment TEXT NOT NULL, tier INTEGER NOT NULL, score INTEGER NOT NULL
            )
            """)
        conn.execute(
            "INSERT INTO news_items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "https://example.com/old",
                "Economic Times",
                "india",
                "RBI policy",
                "https://example.com/old",
                "2026-12-30T09:15:00+05:30",
                "[]",
                "[]",
                "NEUTRAL",
                2,
                60,
            ),
        )
        conn.commit()
        conn.close()

        row = NewsStore(path).recent(now=NOW)[0]
        assert row["badge"] == "MEDIUM"  # backfilled from score 60

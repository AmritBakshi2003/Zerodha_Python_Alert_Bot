"""N2: non-blocking RSS ingestion with dedup and per-ticker cooldown."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pandas as pd

from kite_alerts.news.parser import parse_feed
from kite_alerts.news.sources import FeedSource
from kite_alerts.news.store import NewsStore
from kite_alerts.news.worker import NewsWorker

FEED = FeedSource("test_feed", "Test Feed", "https://example.com/rss", "india", 2)

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>Test Feed</title>
<item><title>NSE:NIFTY 50 markets rally on strong bank earnings</title>
<link>https://example.com/a</link><guid>https://example.com/a</guid>
<pubDate>Mon, 30 Dec 2026 09:15:00 +0530</pubDate></item>
<item><title>NSE:NIFTY 50 shares plunge on profit warning</title>
<link>https://example.com/b</link><guid>https://example.com/b</guid>
<pubDate>Mon, 30 Dec 2026 09:20:00 +0530</pubDate></item>
</channel></rss>"""

NOW = "2026-12-30T09:15:00+05:30"


class TestParser:
    def test_rss_items_are_normalised(self) -> None:
        items = parse_feed(RSS, FEED)
        assert len(items) == 2
        assert items[0]["source"] == "Test Feed"
        assert items[0]["region"] == "india"
        assert items[0]["guid"] == "https://example.com/a"
        assert "09:15" in items[0]["published_at"] or "2026" in items[0]["published_at"]


class TestWorker:
    def test_step_funnels_dedups_and_cools_down(self, tmp_path: Path) -> None:
        store = NewsStore(tmp_path / "news.db")
        store.add_keyword("rally", "NSE:NIFTY 50")
        store.add_keyword("plunge", "NSE:NIFTY 50")

        async def fake_fetch(url: str) -> str:
            return RSS

        worker = NewsWorker(
            store=store,
            feeds=(FEED,),
            fetch=fake_fetch,
            cooldown_seconds=3600,
            clock=lambda: pd.Timestamp("2026-12-30 10:00", tz="Asia/Kolkata"),
        )
        asyncio.run(worker.step())
        rows = store.recent(now=NOW)
        assert len(rows) == 1  # both items share the ticker -> cooldown suppresses the second
        row = rows[0]
        assert row["sentiment"] == "BULLISH"
        assert "rally" in row["matched_keywords"]
        assert "NSE:NIFTY 50" in row["matched_tickers"]
        assert row["badge"] if "badge" in row else row["tier"] == 2

        asyncio.run(worker.step())
        assert len(store.recent(now=NOW)) == 1  # GUID dedup on next poll

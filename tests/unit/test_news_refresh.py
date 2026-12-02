"""N6: on-demand news refresh for stateless (serverless) deployments.

A Vercel instance has its own ephemeral store and its lifespan-bound worker is
cancelled when the response ends, so a background poll cannot reliably populate
the feed that a later request reads. ``refresh_if_empty`` lets the reading
request fetch once when its instance has nothing yet, throttled so it cannot
poll repeatedly.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pandas as pd

from kite_alerts.news.sources import FeedSource
from kite_alerts.news.store import NewsStore
from kite_alerts.news.worker import NewsWorker
from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient

FEED = FeedSource("et", "Economic Times", "https://example.com/rss", "india", 2)
NOW = pd.Timestamp("2026-12-30 10:00", tz="Asia/Kolkata")
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>Economic Times</title>
<item><title>RBI keeps policy rates steady amid inflation concerns</title>
<link>https://example.com/rbi</link><guid>https://example.com/rbi</guid>
<pubDate>Mon, 30 Dec 2026 09:15:00 +0530</pubDate></item>
</channel></rss>"""
EMPTY_RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>Economic Times</title>
<item><title>Unrelated international sports result</title>
<link>https://example.com/sport</link><guid>https://example.com/sport</guid>
<pubDate>Mon, 30 Dec 2026 09:15:00 +0530</pubDate></item>
</channel></rss>"""
RSS_NEXT = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>Economic Times</title>
<item><title>RBI raises repo rate unexpectedly</title>
<link>https://example.com/rbi-next</link><guid>https://example.com/rbi-next</guid>
<pubDate>Mon, 30 Dec 2026 09:30:00 +0530</pubDate></item>
</channel></rss>"""


def _store(path: Path) -> NewsStore:
    store = NewsStore(path)
    store.add_keyword("RBI")
    return store


class TestRefreshIfEmpty:
    def test_fetches_when_store_has_no_items(self, tmp_path: Path) -> None:
        store = _store(tmp_path / "news.db")
        calls: list[str] = []

        async def fetch(url: str) -> str:
            calls.append(url)
            return RSS

        worker = NewsWorker(store=store, feeds=(FEED,), fetch=fetch, clock=lambda: NOW)
        stored = asyncio.run(worker.refresh_if_empty())
        assert stored == 1
        assert calls == [FEED.url]
        assert len(store.recent(now=NOW)) == 1

    def test_skips_fetch_when_items_already_exist(self, tmp_path: Path) -> None:
        store = _store(tmp_path / "news.db")
        store.add(
            {
                "guid": "https://example.com/existing",
                "source": "Economic Times",
                "region": "india",
                "title": "RBI policy note",
                "link": "https://example.com/existing",
                "published_at": "2026-12-30T09:15:00+05:30",
                "matched_keywords": ["RBI"],
                "matched_tickers": [],
                "sentiment": "NEUTRAL",
                "badge": "MEDIUM",
                "tier": 2,
                "score": 60,
            }
        )
        calls: list[str] = []

        async def fetch(url: str) -> str:
            calls.append(url)
            return RSS

        worker = NewsWorker(store=store, feeds=(FEED,), fetch=fetch, clock=lambda: NOW)
        assert asyncio.run(worker.refresh_if_empty()) == 0
        assert calls == []

    def test_cooldown_throttles_repeated_fetches(self, tmp_path: Path) -> None:
        store = _store(tmp_path / "news.db")  # nothing matches RSS below
        calls: list[str] = []

        async def fetch(url: str) -> str:
            calls.append(url)
            return EMPTY_RSS

        now = [NOW]
        worker = NewsWorker(
            store=store,
            feeds=(FEED,),
            fetch=fetch,
            clock=lambda: now[0],
            refresh_cooldown_seconds=60,
        )
        asyncio.run(worker.refresh_if_empty())
        asyncio.run(worker.refresh_if_empty())
        assert len(calls) == 1
        now[0] = NOW + pd.Timedelta(seconds=61)
        asyncio.run(worker.refresh_if_empty())
        assert len(calls) == 2


class TestNewsRouteRefresh:
    def test_route_populates_an_empty_instance_store(self, tmp_path: Path) -> None:
        store = _store(tmp_path / "news.db")
        calls: list[str] = []

        async def fetch(url: str) -> str:
            calls.append(url)
            return RSS

        worker = NewsWorker(
            store=store, feeds=(FEED,), fetch=fetch, enabled=False, clock=lambda: NOW
        )
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        context.news_store = store
        context.news_worker = worker
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            first = client.get("/api/news").json()
            second = client.get("/api/news").json()
        assert first["items"], "the reading request must populate a cold instance"
        assert [row["title"] for row in first["items"]] == [row["title"] for row in second["items"]]
        assert calls == [FEED.url], "a populated store must not re-fetch"

    def test_manual_refresh_forces_a_new_poll(self, tmp_path: Path) -> None:
        store = _store(tmp_path / "news.db")
        pages = iter([RSS, RSS_NEXT])

        async def fetch(url: str) -> str:
            return next(pages)

        worker = NewsWorker(
            store=store, feeds=(FEED,), fetch=fetch, enabled=False, clock=lambda: NOW
        )
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        context.news_store = store
        context.news_worker = worker
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            first = client.get("/api/news").json()  # cold instance: refresh_if_empty polls once
            refreshed = client.get("/api/news/refresh").json()  # forced poll even though populated
            after = client.get("/api/news").json()
        assert first["total"] == 1
        assert refreshed == {"ok": True, "stored": 1, "total": 2, "available": True}
        assert [row["title"] for row in after["items"]] == [
            "RBI raises repo rate unexpectedly",
            "RBI keeps policy rates steady amid inflation concerns",
        ]

    def test_manual_refresh_button_is_wired(self) -> None:
        from pathlib import Path as _Path

        static = _Path(__file__).resolve().parents[2] / "src" / "kite_alerts" / "ui" / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        app = (static / "app.js").read_text(encoding="utf-8")
        assert 'id="news-refresh"' in html
        assert "/api/news/refresh" in app
        assert "refreshNewsNow" in app

"""Editing keyword rules must change what the RSS worker actually stores.

The Settings panel mutates ``context.news_store``; the worker reads
``store.keywords()`` on every poll. This test proves the funnel is dynamic
rather than a hard-coded tag list: disable one rule, add another, and the next
poll stores only the headline matching the new rule.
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
RALLY = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>ET</title>
<item><title>Index rally lifts markets to a record high</title>
<link>https://example.com/rally</link><guid>https://example.com/rally</guid>
<pubDate>Mon, 30 Dec 2026 09:15:00 +0530</pubDate></item>
</channel></rss>"""
IPO = """<?xml version="1.0"?><rss version="2.0"><channel>
<title>ET</title>
<item><title>A new IPO opens for subscription today</title>
<link>https://example.com/ipo</link><guid>https://example.com/ipo</guid>
<pubDate>Mon, 30 Dec 2026 09:20:00 +0530</pubDate></item>
<item><title>Another rally extends the winning streak</title>
<link>https://example.com/rally2</link><guid>https://example.com/rally2</guid>
<pubDate>Mon, 30 Dec 2026 09:25:00 +0530</pubDate></item>
</channel></rss>"""


def _worker(store: NewsStore, feed_xml: list[str]) -> NewsWorker:
    pages = iter(feed_xml)

    async def fetch(url: str) -> str:
        return next(pages)

    return NewsWorker(store=store, feeds=(FEED,), fetch=fetch, clock=lambda: NOW)


def test_disabling_and_adding_rules_changes_the_next_poll(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.db")
    rally = store.add_keyword("rally")
    asyncio.run(_worker(store, [RALLY]).step())
    assert [row["title"] for row in store.recent(now=NOW)] == [
        "Index rally lifts markets to a record high"
    ]

    store.update_keyword(rally["id"], enabled=False)
    store.add_keyword("IPO")
    asyncio.run(_worker(store, [IPO]).step())

    titles = [row["title"] for row in store.recent(now=NOW)]
    assert "A new IPO opens for subscription today" in titles
    message = "a disabled keyword must stop matching fresh headlines"
    assert "Another rally extends the winning streak" not in titles, message


def test_settings_api_mutation_reaches_the_worker_store(tmp_path: Path) -> None:
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    store = context.news_store
    assert store is not None
    for row in list(store.keywords()):
        assert store.delete_keyword(row["id"])
    ipo = store.add_keyword("IPO")

    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        response = client.put(f"/api/news/keywords/{ipo['id']}", json={"enabled": False})
        assert response.status_code == 200

    assert not next(row for row in store.keywords() if row["keyword"] == "IPO")["enabled"]
    asyncio.run(_worker(store, [IPO]).step())
    assert store.recent(now=NOW) == [], "the disabled rule must not store its headline"

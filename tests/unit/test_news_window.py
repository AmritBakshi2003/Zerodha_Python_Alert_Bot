"""N1 follow-up: block news older than the current calendar month."""

from __future__ import annotations

from pathlib import Path

from kite_alerts.news.window import within_month


def test_month_start_and_window() -> None:
    now = "2026-11-30T09:15:00+05:30"
    assert within_month("2026-11-01T00:00:00+05:30", now) is True
    assert within_month("2026-11-30T23:59:00+05:30", now) is True
    assert within_month("2026-10-31T23:59:00+05:30", now) is False
    assert within_month("2026-09-15T10:00:00+05:30", now) is False


def test_store_recent_blocks_last_month(tmp_path: Path) -> None:
    from kite_alerts.news.store import NewsStore

    store = NewsStore(tmp_path / "news.db")
    store.add({"guid": "old", "published_at": "2026-10-31T09:00:00+05:30", "title": "old"})
    store.add({"guid": "new", "published_at": "2026-11-01T09:00:00+05:30", "title": "new"})
    assert [row["guid"] for row in store.recent(now="2026-11-30T09:15:00+05:30")] == ["new"]


def test_store_prune_drops_out_of_month(tmp_path: Path) -> None:
    from kite_alerts.news.store import NewsStore

    store = NewsStore(tmp_path / "news.db")
    store.add({"guid": "old", "published_at": "2026-11-30T09:00:00+05:30", "title": "old"})
    store.add({"guid": "new", "published_at": "2026-12-30T09:00:00+05:30", "title": "new"})
    assert store.prune(now="2026-12-30T09:15:00+05:30") == 1
    assert [row["guid"] for row in store.recent(now="2026-12-30T09:15:00+05:30")] == ["new"]


def test_worker_does_not_store_out_of_month(tmp_path, monkeypatch) -> None:
    import asyncio

    from kite_alerts.news.sources import FEEDS
    from kite_alerts.news.store import NewsStore
    from kite_alerts.news.worker import NewsWorker

    store = NewsStore(tmp_path / "news.db")
    store.add_keyword("rally")
    rss = """<?xml version="1.0"?><rss version="2.0"><channel>
    <item><title>rally today</title><guid>a</guid><link>https://e/a</link>
    <pubDate>Mon, 30 Dec 2026 09:00:00 +0530</pubDate></item>
    <item><title>rally old</title><guid>b</guid><link>https://e/b</link>
    <pubDate>Sat, 30 Nov 2026 09:00:00 +0530</pubDate></item>
    </channel></rss>"""

    async def fake_fetch(url: str) -> str:
        return rss

    worker = NewsWorker(
        store=store,
        feeds=(FEEDS[0],),
        fetch=fake_fetch,
        clock=lambda: __import__("pandas").Timestamp("2026-12-30 10:00", tz="Asia/Kolkata"),
    )
    asyncio.run(worker.step())
    assert [row["guid"] for row in store.recent(now="2026-12-30T09:15:00+05:30")] == ["a"]

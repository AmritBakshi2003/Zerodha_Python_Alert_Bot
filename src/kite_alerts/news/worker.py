"""Async, non-blocking live RSS news ingestion.

Runs in the dashboard process (never the trading loop). Every fetched headline
is funnelled through the live keyword rules, deduplicated by GUID, labelled with
sentiment + source trust, and rate-limited per ticker before storage.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import aiohttp
import pandas as pd

from ..core.clock import IST
from .parser import parse_feed
from .sentiment import sentiment_of
from .sources import FEEDS, FeedSource
from .store import NewsStore
from .trust import trust_for
from .window import within_month


async def _http_fetch(url: str) -> str:
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session, session.get(url) as response:
        response.raise_for_status()
        return await response.text()


@dataclass
class NewsWorker:
    store: NewsStore
    feeds: tuple[FeedSource, ...] = FEEDS
    fetch: Callable[[str], Awaitable[str]] | None = None
    interval_seconds: float = 30.0
    cooldown_seconds: float = 300.0
    #: Minimum gap between two on-demand refreshes on the same instance.
    refresh_cooldown_seconds: float = 60.0
    enabled: bool = True
    clock: Callable[[], pd.Timestamp] = lambda: pd.Timestamp.now(tz=IST)
    _last_ticker: dict[str, pd.Timestamp] = field(default_factory=dict, init=False)
    _last_refresh: pd.Timestamp | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        if self.fetch is None:
            self.fetch = _http_fetch

    async def step(self) -> int:
        """One poll of all feeds; returns the number of rows stored."""
        assert self.fetch is not None
        now = self.clock()
        keywords = [row for row in self.store.keywords() if row["enabled"]]
        if not keywords:
            return 0
        stored = 0
        corroboration: dict[str, set[str]] = {}
        collected: list[tuple[FeedSource, dict[str, Any]]] = []
        for feed in self.feeds:
            try:
                xml = await self.fetch(feed.url)
                for item in parse_feed(xml, feed):
                    collected.append((feed, item))
                    for ticker in _matched_tickers(item["title"], keywords):
                        corroboration.setdefault(ticker, set()).add(feed.id)
            except Exception:
                continue  # one failing feed must not stop the others

        for feed, item in collected:
            if not within_month(item["published_at"], now):
                continue  # block headlines older than the current calendar month
            title = item["title"]
            matched = [k["keyword"] for k in keywords if k["keyword"].lower() in title.lower()]
            tickers = _matched_tickers(title, keywords)
            if not matched and not tickers:
                continue
            fresh = False
            for ticker in tickers:
                previous = self._last_ticker.get(ticker)
                if previous is None or (now - previous).total_seconds() >= self.cooldown_seconds:
                    fresh = True
            if not fresh and not tickers:
                fresh = True  # keyword-only news has no ticker cooldown
            if not fresh:
                continue
            score_boost = max((len(sources) - 1 for sources in corroboration.values()), default=0)
            badge, score = trust_for(feed.tier, corroboration=score_boost)
            if self.store.add(
                {
                    **item,
                    "matched_keywords": matched,
                    "matched_tickers": tickers,
                    "sentiment": sentiment_of(title),
                    "badge": badge,
                    "score": score,
                }
            ):
                stored += 1
            for ticker in tickers:
                self._last_ticker[ticker] = now
        return stored

    async def refresh_if_empty(self, *, min_rows: int = 1) -> int:
        """Fetch once when this instance has no current-month headlines.

        A serverless instance has its own ephemeral store and the lifespan task
        is cancelled when the response ends, so a background poll cannot
        reliably populate the feed a later request reads. The reading request
        calls this instead; the cooldown stops a busy feed re-polling on every
        call. Returns the number of rows stored (0 means nothing to do).
        """
        if len(self.store.recent(limit=min_rows)) >= min_rows:
            return 0
        now = self.clock()
        if (
            self._last_refresh is not None
            and (now - self._last_refresh).total_seconds() < self.refresh_cooldown_seconds
        ):
            return 0
        self._last_refresh = now
        return await self.step()

    async def run(self) -> None:
        """Poll forever; the caller cancels this task on shutdown."""
        while self.enabled:
            await self.step()
            await asyncio.sleep(max(1.0, self.interval_seconds))


def _matched_tickers(title: str, keywords: list[dict[str, Any]]) -> list[str]:
    upper = title.upper()
    return [k["ticker"] for k in keywords if k.get("ticker") and k["ticker"] in upper]

"""RSS parsing (blocking feedparser call runs in a worker thread)."""

from __future__ import annotations

import asyncio
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser

from .sources import FeedSource


def parse_feed(xml: str, feed: FeedSource) -> list[dict[str, Any]]:
    """Normalise RSS entries into labelled news rows (source/region/tier)."""
    parsed = feedparser.parse(xml)
    items: list[dict[str, Any]] = []
    for entry in parsed.get("entries", []):
        link = str(entry.get("link") or "")
        guid = str(entry.get("guid") or link)
        if not guid:
            continue
        published = str(entry.get("published") or "")
        try:
            published_at = parsedate_to_datetime(published).isoformat()
        except (TypeError, ValueError):
            published_at = published
        items.append(
            {
                "guid": guid,
                "source": feed.label,
                "source_id": feed.id,
                "region": feed.region,
                "tier": feed.tier,
                "title": str(entry.get("title") or ""),
                "link": link,
                "published_at": published_at,
            }
        )
    return items


async def parse_feed_async(xml: str, feed: FeedSource) -> list[dict[str, Any]]:
    """Non-blocking wrapper: feedparser.parse is synchronous inside."""
    return await asyncio.to_thread(parse_feed, xml, feed)

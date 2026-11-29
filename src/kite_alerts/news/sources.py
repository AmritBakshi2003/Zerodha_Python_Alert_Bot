"""Fixed, free RSS feed allowlist — no user-supplied URLs (SSRF-safe).

URLs were checked live before being added (Nov 2026). Direct NSE and
Moneycontrol RSS endpoints were unavailable from this machine, so those entries
use Google News RSS search queries and are labelled tier 3 (aggregator).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FeedSource:
    id: str
    label: str
    url: str
    region: str  # india | world
    tier: int  # 1 official, 2 established press, 3 aggregator


FEEDS: tuple[FeedSource, ...] = (
    FeedSource(
        "nse_announcements",
        "NSE announcements (via Google News)",
        "https://news.google.com/rss/search?q=NSE+announcements&hl=en-IN&gl=IN&ceid=IN:en",
        "india",
        3,
    ),
    FeedSource(
        "economic_times",
        "Economic Times",
        "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
        "india",
        2,
    ),
    FeedSource(
        "livemint",
        "Mint Markets",
        "https://www.livemint.com/rss/markets",
        "india",
        2,
    ),
    FeedSource(
        "moneycontrol",
        "Moneycontrol (via Google News)",
        "https://news.google.com/rss/search?q=Moneycontrol+markets&hl=en-IN&gl=IN&ceid=IN:en",
        "india",
        3,
    ),
    FeedSource(
        "reuters_global",
        "Reuters / Global Macro (via Google News)",
        "https://news.google.com/rss/search?q=Reuters+global+markets&hl=en-US&gl=US&ceid=US:en",
        "world",
        3,
    ),
)

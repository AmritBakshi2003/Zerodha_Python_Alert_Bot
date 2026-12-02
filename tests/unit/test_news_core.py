"""N1: news sources, sentiment, trust scoring and SQLite store."""

from __future__ import annotations

from pathlib import Path

import pytest

from kite_alerts.news.sentiment import sentiment_of
from kite_alerts.news.sources import FEEDS
from kite_alerts.news.store import NewsStore
from kite_alerts.news.trust import trust_for


def _item(guid: str, **overrides) -> dict:
    row = {
        "guid": guid,
        "source": "Economic Times",
        "region": "india",
        "title": "Markets rally as rates fall",
        "link": "https://example.com/" + guid,
        "published_at": "2026-12-30T09:15:00+05:30",
        "matched_keywords": ["rally"],
        "matched_tickers": ["NSE:NIFTY 50"],
        "sentiment": "BULLISH",
        "tier": 2,
        "score": 60,
    }
    row.update(overrides)
    return row


NOW = "2026-12-30T09:15:00+05:30"


class TestSources:
    def test_fixed_allowlist_with_regions_and_tiers(self) -> None:
        assert len(FEEDS) >= 5
        assert {feed.region for feed in FEEDS} >= {"india", "world"}
        assert {feed.tier for feed in FEEDS} >= {2, 3}
        assert len({feed.url for feed in FEEDS}) == len(FEEDS)
        for feed in FEEDS:
            assert feed.url.startswith("https://")


class TestSentiment:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Markets rally as earnings beat estimates", "BULLISH"),
            ("Shares plunge on profit warning", "BEARISH"),
            ("The index traded sideways", "NEUTRAL"),
        ],
    )
    def test_lexicon(self, text: str, expected: str) -> None:
        assert sentiment_of(text) == expected


class TestTrust:
    def test_tier_and_corroboration(self) -> None:
        assert trust_for(1)[0] == "VERIFIED"
        assert trust_for(2)[0] == "MEDIUM"
        assert trust_for(3)[0] == "LOW"
        assert trust_for(2)[1] < trust_for(1)[1]
        assert trust_for(2, corroboration=2)[1] > trust_for(2)[1]


class TestNewsStore:
    def test_dedup_and_region_filter(self, tmp_path: Path) -> None:
        store = NewsStore(tmp_path / "news.db")
        assert store.add(_item("a")) is True
        assert store.add(_item("a")) is False
        assert store.add(_item("b", region="world", source="Reuters")) is True
        assert len(store.recent(now=NOW)) == 2
        assert [row["guid"] for row in store.recent(region="world", now=NOW)] == ["b"]

    def test_keyword_crud(self, tmp_path: Path) -> None:
        store = NewsStore(tmp_path / "news.db")
        first = store.add_keyword("rally", "NSE:NIFTY 50")
        assert first["keyword"] == "rally"
        assert len(store.keywords()) == 1
        store.update_keyword(first["id"], keyword="breakout", enabled=False)
        updated = store.keywords()[0]
        assert updated["keyword"] == "breakout"
        assert updated["enabled"] is False
        store.delete_keyword(first["id"])
        assert store.keywords() == []

    def test_prune_keeps_current_month(self, tmp_path: Path) -> None:
        store = NewsStore(tmp_path / "news.db")
        store.add(_item("old", published_at="2026-11-30T09:15:00+05:30"))
        store.add(_item("recent", published_at="2026-12-30T09:15:00+05:30"))
        assert store.prune(now="2026-12-30T09:15:00+05:30") == 1
        assert [row["guid"] for row in store.recent(now=NOW)] == ["recent"]

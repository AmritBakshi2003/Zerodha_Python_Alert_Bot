"""Sector board scoring, news tone, coverage and the read-only endpoint."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from kite_alerts.core.clock import IST
from kite_alerts.news.store import NewsStore
from kite_alerts.ui.chart.sectors import (
    NEWS_WEIGHT,
    Sector,
    SectorBoard,
    load_sector_config,
    percentile_rank,
    rank_sectors,
    sector_news_tone,
)
from kite_alerts.ui.chart.types import Candle, SourceError
from unit.ui_support_c3 import make_chart_client, make_chart_context


def _candle(day: int, minute: int, close: float) -> Candle:
    stamp = dt.datetime(2026, 11, day, 9, minute, tzinfo=IST)
    return Candle(
        time=int(stamp.timestamp()),
        open=close,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=1000.0,
    )


def _series(*, first: float, second: float) -> tuple[Candle, ...]:
    prior = tuple(_candle(16, 15 + index, first) for index in range(6))
    latest = tuple(_candle(17, 15 + index, second) for index in range(6))
    return prior + latest


def _row(name: str, change: float, breadth: float, rs: float, coverage: int = 5) -> dict:
    return {
        "id": name.lower(),
        "name": name,
        "change_pct": change,
        "breadth_pct": breadth,
        "relative_strength_pct": rs,
        "coverage": coverage,
        "constituents": 5,
        "total": 5,
        "score": 0.0,
        "rank": None,
        "badge": "",
        "news": {"used": False, "tone": 0.0, "sources": [], "label": "", "headlines": []},
        "evidence": {"top_contributors": [], "headlines": []},
    }


class TestConfig:
    def test_loads_the_shipped_default(self) -> None:
        root = Path(__file__).resolve().parents[2]
        config = load_sector_config(root / "config" / "sectors.yaml")
        assert config.as_of
        assert len(config.sectors) >= 5
        assert config.symbol_count <= 60
        assert all(
            symbol.startswith("NSE:") for sector in config.sectors for symbol in sector.symbols
        )

    def test_missing_file_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(OSError):
            load_sector_config(tmp_path / "missing.yaml")

    def test_cap_is_enforced(self, tmp_path: Path) -> None:
        path = tmp_path / "sectors.yaml"
        symbols = ", ".join(f"NSE:S{index}" for index in range(61))
        path.write_text(
            "as_of: '2026-10-01'\nsectors:\n"
            f"  - id: big\n    name: Big\n    symbols: [{symbols}]\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError):
            load_sector_config(path)


class TestScoring:
    def test_percentile_rank_handles_ties(self) -> None:
        assert percentile_rank([1.0, 2.0, 3.0], 3.0) == pytest.approx(1.0)
        assert percentile_rank([1.0, 1.0, 1.0], 1.0) == pytest.approx(0.5)

    def test_rank_requires_at_least_five_sectors(self) -> None:
        rows = [_row(f"S{index}", 1.0, 60.0, 1.0) for index in range(4)]
        result = rank_sectors(rows, 0.65)
        assert result["ranked"] is False
        assert result["state"] == "insufficient_data"

    def test_booming_needs_rank_breadth_and_coverage(self) -> None:
        rows = [
            _row("Leader", 5.0, 80.0, 4.0, coverage=5),
            _row("Second", 4.0, 70.0, 3.0, coverage=5),
            *[_row(f"Flat{index}", 0.0, 50.0, 0.0) for index in range(4)],
        ]
        result = rank_sectors(rows, 0.65)
        assert result["ranked"] is True
        assert result["sectors"][0]["badge"] == "BOOMING"
        assert result["sectors"][1]["badge"] == "BOOMING"

    def test_low_breadth_cannot_boom(self) -> None:
        rows = [
            _row("Leader", 5.0, 40.0, 4.0, coverage=5),
            _row("Second", 4.0, 40.0, 3.0, coverage=5),
            *[_row(f"Flat{index}", 0.0, 30.0, 0.0) for index in range(4)],
        ]
        result = rank_sectors(rows, 0.65)
        assert result["sectors"][0]["badge"] != "BOOMING"

    def test_low_coverage_cannot_boom(self) -> None:
        rows = [
            _row("Leader", 5.0, 80.0, 4.0, coverage=2),
            _row("Second", 4.0, 70.0, 3.0, coverage=2),
            *[_row(f"Flat{index}", 0.0, 50.0, 0.0) for index in range(4)],
        ]
        result = rank_sectors(rows, 0.65)
        assert all(row["badge"] != "BOOMING" for row in result["sectors"])

    def test_news_weight_is_at_most_fifteen_percent(self) -> None:
        rows = [
            _row("News", 1.0, 60.0, 1.0),
            *[_row(f"Other{index}", 1.0, 60.0, 1.0) for index in range(5)],
        ]
        rows[0]["news"] = {"used": True, "tone": 1.0, "sources": ["a", "b"]}
        result = rank_sectors(rows, 0.65)
        news_score = next(row for row in result["sectors"] if row["name"] == "News")["score"]
        assert news_score <= 0.5 + NEWS_WEIGHT / 2.0 + 1e-9


class TestNewsTone:
    def test_needs_two_distinct_sources(self) -> None:
        sector = Sector(id="it", name="IT", symbols=("NSE:TCS",))
        items = [
            {
                "title": "IT stocks rally",
                "source": "one",
                "badge": "MEDIUM",
                "sentiment": "BULLISH",
                "matched_keywords": [],
                "matched_tickers": [],
            }
        ]
        assert sector_news_tone(sector, items)["used"] is False

    def test_ignores_low_trust_and_substrings(self) -> None:
        sector = Sector(id="it", name="IT", symbols=("NSE:TCS",))
        items = [
            {
                "title": "Profits with strong growth",
                "source": "one",
                "badge": "MEDIUM",
                "sentiment": "BULLISH",
                "matched_keywords": [],
                "matched_tickers": [],
            },
            {
                "title": "IT stocks rally",
                "source": "two",
                "badge": "LOW",
                "sentiment": "BULLISH",
                "matched_keywords": [],
                "matched_tickers": [],
            },
        ]
        tone = sector_news_tone(sector, items)
        assert tone["used"] is False
        assert tone["sources"] == []

    def test_two_sources_produce_a_labelled_tone(self) -> None:
        sector = Sector(id="it", name="IT", symbols=("NSE:TCS",))
        items = [
            {
                "title": "IT stocks rally",
                "source": "one",
                "badge": "MEDIUM",
                "sentiment": "BULLISH",
                "matched_keywords": [],
                "matched_tickers": [],
            },
            {
                "title": "IT results beat estimates",
                "source": "two",
                "badge": "MEDIUM",
                "sentiment": "BULLISH",
                "matched_keywords": [],
                "matched_tickers": [],
            },
        ]
        tone = sector_news_tone(sector, items)
        assert tone["used"] is True
        assert tone["tone"] == pytest.approx(1.0)
        assert tone["label"] == "keyword tone, low confidence"


class TestBoard:
    def _config(self, tmp_path: Path, count: int = 5) -> Path:
        lines = ["as_of: '2026-10-01'", "threshold: 0.65", "sectors:"]
        for index in range(count):
            lines += [
                f"  - id: s{index}",
                f"    name: S{index}",
                f"    symbols: [NSE:S{index}]",
            ]
        path = tmp_path / "sectors.yaml"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_median_change_and_breadth(self, tmp_path: Path) -> None:
        changes = {f"NSE:S{index}": index for index in range(5)}
        board = SectorBoard(
            config=load_sector_config(self._config(tmp_path)),
            fetch=lambda symbol: _series(first=100.0, second=100.0 + changes.get(symbol, 0) * 0.5),
            clock=lambda: dt.datetime(2026, 11, 17, 12, 0, tzinfo=IST).timestamp(),
        )
        body = board.payload()
        first = body["sectors"][0]
        assert first["constituents"] == 1
        assert first["coverage"] == 1
        assert body["ranked"] is True

    def test_unresolvable_symbols_reduce_coverage(self, tmp_path: Path) -> None:
        board = SectorBoard(
            config=load_sector_config(self._config(tmp_path)),
            fetch=lambda symbol: None,
            clock=lambda: dt.datetime(2026, 11, 17, 12, 0, tzinfo=IST).timestamp(),
        )
        body = board.payload()
        assert body["ranked"] is False
        assert body["state"] == "insufficient_data"
        assert all(row["coverage"] == 0 for row in body["sectors"])

    def test_rate_limit_serves_last_good_with_stale_flag(self, tmp_path: Path) -> None:
        calls = {"n": 0}
        clock = {"now": dt.datetime(2026, 11, 17, 12, 0, tzinfo=IST).timestamp()}

        def fetch(symbol: str) -> tuple[Candle, ...]:
            calls["n"] += 1
            if calls["n"] > 6:
                raise SourceError("rate limited", code="rate_limited")
            return _series(first=100.0, second=101.0)

        board = SectorBoard(
            config=load_sector_config(self._config(tmp_path)),
            fetch=fetch,
            clock=lambda: clock["now"],
            ttl=1.0,
        )
        first = board.payload()
        assert first["stale"] is False
        clock["now"] += 2.0
        second = board.payload()
        assert second["stale"] is True
        assert second["sectors"]


class TestSectorsEndpoint:
    def _config(self, tmp_path: Path, count: int = 5) -> Path:
        lines = ["as_of: '2026-10-01'", "threshold: 0.65", "sectors:"]
        for index in range(count):
            lines += [
                f"  - id: s{index}",
                f"    name: S{index}",
                f"    symbols: [NSE:S{index}]",
            ]
        path = tmp_path / "sectors.yaml"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_contract_with_five_sectors(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        with make_chart_client(context) as client:
            response = client.get("/api/chart/sectors", params={"source": "nse_delayed"})
        assert response.status_code == 200
        body = response.json()
        assert body["badge"] == "DELAYED"
        assert body["ranked"] is True
        assert body["as_of"].startswith("2026-11-16")
        assert body["notice"].startswith("Display-only")
        assert body["sectors"][0]["evidence"] is not None
        assert any(tile["state"] == "info_only" for tile in body["showcase"])

    def test_missing_config_is_a_graceful_200(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = tmp_path / "missing.yaml"
        with make_chart_client(context) as client:
            response = client.get("/api/chart/sectors", params={"source": "nse_delayed"})
        assert response.status_code == 200
        assert response.json()["state"] == "unavailable"

    def test_crypto_source_works_for_sectors(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        with make_chart_client(context) as client:
            response = client.get("/api/chart/sectors", params={"source": "crypto_showcase"})
        assert response.status_code == 200
        body = response.json()
        assert body["state"] != "unavailable"
        assert body["badge"] == "DELAYED"


class TestSectorBoomEndpoint:
    def _config(self, tmp_path: Path) -> Path:
        lines = [
            "as_of: '2026-10-01'",
            "threshold: 0.65",
            "sectors:",
            "  - id: energy",
            "    name: Energy",
            "    symbols: [NSE:RELIANCE, NSE:ONGC, NSE:BPCL]",
            "  - id: it",
            "    name: IT",
            "    symbols: [NSE:TCS, NSE:INFY, NSE:WIPRO]",
            "  - id: banking",
            "    name: Banking",
            "    symbols: [NSE:HDFCBANK, NSE:ICICIBANK, NSE:SBIN]",
            "  - id: auto",
            "    name: Auto",
            "    symbols: [NSE:MARUTI, NSE:TATAMOTORS, NSE:M&M]",
            "  - id: pharma",
            "    name: Pharma",
            "    symbols: [NSE:SUNPHARMA, NSE:DRREDDY, NSE:CIPLA]",
        ]
        path = tmp_path / "sectors.yaml"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def _news_item(
        self,
        guid: str,
        title: str,
        tickers: list[str],
        tier: int = 2,
        region: str = "india",
    ) -> dict:
        return {
            "guid": guid,
            "source": "source-a",
            "region": region,
            "title": title,
            "link": f"https://example.com/{guid}",
            "published_at": "2026-11-16 10:00:00",
            "matched_keywords": [],
            "matched_tickers": tickers,
            "sentiment": "NEUTRAL",
            "badge": "MEDIUM",
            "tier": tier,
            "score": 60,
        }

    def test_returns_ranked_sectors_with_sentiment_and_movers(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        # Bullish news for Energy (RELIANCE) and IT (TCS)
        store.add(self._news_item("n1", "Reliance rallies on strong earnings", ["NSE:RELIANCE"]))
        store.add(self._news_item("n2", "IT stocks surge on budget hopes", ["NSE:TCS"]))
        store.add(self._news_item("n3", "Banking sector sees mixed cues", ["NSE:HDFCBANK"]))

        with make_chart_client(context) as client:
            response = client.get("/api/chart/zone/sector-boom", params={"source": "nse_delayed"})

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["region"] == "india"
        assert body["badge"] == "DELAYED"
        assert len(body["sectors"]) == 3
        # Sectors ranked by sentiment_score descending
        scores = [s["sentiment_score"] for s in body["sectors"]]
        assert scores == sorted(scores, reverse=True)
        # Each sector has required fields
        for sector in body["sectors"]:
            assert "id" in sector
            assert "name" in sector
            assert "sentiment_score" in sector
            assert "badge" in sector
            assert "mover_count" in sector
            assert "rank" in sector
            assert sector["rank"] is not None

    def test_unsupported_source_works_for_sector_boom(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        store.add(self._news_item("n1", "Reliance rallies on strong earnings", ["NSE:RELIANCE"]))

        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/zone/sector-boom", params={"source": "crypto_showcase"}
            )

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        # Source-independent: badge reflects the NSE source used internally
        assert body["badge"] == "DELAYED"

    def test_missing_news_store_returns_empty_sectors(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        # context.news_store is None by default

        with make_chart_client(context) as client:
            response = client.get("/api/chart/zone/sector-boom", params={"source": "nse_delayed"})

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["sectors"] == []
        assert body["ranked"] is False

    def test_missing_config_returns_unavailable(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = tmp_path / "missing.yaml"
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        with make_chart_client(context) as client:
            response = client.get("/api/chart/zone/sector-boom", params={"source": "nse_delayed"})

        assert response.status_code == 200
        assert response.json()["state"] == "unavailable"

    def test_region_parameter_filters_news(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        store.add(self._news_item("n1", "Reliance rallies", ["NSE:RELIANCE"], region="india"))
        store.add(self._news_item("n2", "TCS surges", ["NSE:TCS"], region="us"))

        with make_chart_client(context) as client:
            response = client.get(
                "/api/chart/zone/sector-boom",
                params={"source": "nse_delayed", "region": "india"},
            )

        assert response.status_code == 200
        body = response.json()
        ids = {s["id"] for s in body["sectors"]}
        assert "energy" in ids
        assert "it" not in ids  # US region news should not match India sectors

    def test_badge_from_trust_for(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        # Tier 1 item → VERIFIED badge
        store.add(self._news_item("n1", "Reliance rallies", ["NSE:RELIANCE"], tier=1))

        with make_chart_client(context) as client:
            response = client.get("/api/chart/zone/sector-boom", params={"source": "nse_delayed"})

        assert response.status_code == 200
        body = response.json()
        energy = next(s for s in body["sectors"] if s["id"] == "energy")
        assert energy["badge"] == "VERIFIED"

    def test_mover_count_from_watchlist(self, tmp_path: Path) -> None:
        context, _fake = make_chart_context(tmp_path, clock_value="2026-11-16 12:00")
        context.chart.sectors_config_path = self._config(tmp_path)
        store = NewsStore(tmp_path / "data" / "news.db")
        context.news_store = store

        store.add(self._news_item("n1", "Reliance rallies", ["NSE:RELIANCE"]))

        with make_chart_client(context) as client:
            # Add RELIANCE to watchlist
            client.post(
                "/api/chart/watchlist",
                json={"source": "nse_delayed", "symbol": "NSE:RELIANCE"},
            )
            response = client.get("/api/chart/zone/sector-boom", params={"source": "nse_delayed"})

        assert response.status_code == 200
        body = response.json()
        energy = next(s for s in body["sectors"] if s["id"] == "energy")
        assert energy["mover_count"] == 1  # RELIANCE is in watchlist and in Energy sector

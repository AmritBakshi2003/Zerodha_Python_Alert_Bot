"""Sector boom board: constituent-based aggregation from cached chart candles.

Read-only and display-only. The board never fetches constituents at runtime and
never scrapes NSE; ``config/sectors.yaml`` is the single source of truth.

Known limits (also in ``docs/chart-zone-design.md``): the delayed provider has no
true multi-symbol batch endpoint, so one single-flight refresh fetches each
constituent through the existing per-symbol cache, capped at 60 symbols, with a
>=60 s TTL and stale-while-revalidate. News tone is optional, low weight and
never allowed to promote a sector on its own.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ...core.clock import IST
from .transforms import change_percent_detail, filter_candle_sanity
from .types import Candle

MAX_SYMBOLS = 60
MIN_RANKED_SECTORS = 5
FRESH_SECONDS = 3 * 86400
TTL_SECONDS = 60.0
NEWS_WEIGHT = 0.15


class _RateLimited(Exception):
    """Internal signal: keep serving the last good board."""


@dataclass(frozen=True, slots=True)
class Sector:
    id: str
    name: str
    symbols: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SectorConfig:
    as_of: str
    sectors: tuple[Sector, ...]
    threshold: float = 0.65
    source_note: str = ""

    @property
    def symbol_count(self) -> int:
        return sum(len(sector.symbols) for sector in self.sectors)


def load_sector_config(path: str | Path) -> SectorConfig:
    """Load and bound ``config/sectors.yaml``; raise ``ValueError`` if unusable."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sectors: list[Sector] = []
    for item in raw.get("sectors", []):
        name = str(item.get("name", "")).strip()
        sector_id = str(item.get("id", name)).strip().lower().replace(" ", "_")
        symbols = tuple(
            _normalise_symbol(symbol) for symbol in item.get("symbols", []) if str(symbol).strip()
        )
        if name and symbols:
            sectors.append(Sector(id=sector_id, name=name, symbols=symbols))
    if not sectors:
        raise ValueError("sectors.yaml has no sectors")
    total = sum(len(sector.symbols) for sector in sectors)
    if total > MAX_SYMBOLS:
        raise ValueError(f"sectors.yaml lists {total} symbols; the cap is {MAX_SYMBOLS}")
    return SectorConfig(
        as_of=str(raw.get("as_of", "unknown")),
        sectors=tuple(sectors),
        threshold=float(raw.get("threshold", 0.65)),
        source_note=str(raw.get("source", "")),
    )


def _normalise_symbol(raw: str) -> str:
    symbol = " ".join(str(raw).strip().upper().split())
    if symbol and ":" not in symbol:
        symbol = "NSE:" + symbol
    return symbol


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def percentile_rank(values: Sequence[float], value: float) -> float:
    """Average-tie percentile rank in [0, 1]; 0.5 for a single value."""
    if len(values) <= 1:
        return 0.5
    below = sum(1 for item in values if item < value)
    equal = sum(1 for item in values if item == value)
    return max(0.0, min(1.0, (below + (equal - 1) / 2.0) / (len(values) - 1)))


def _word_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def sector_news_tone(
    sector: Sector,
    items: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Low-confidence keyword tone, used only when >= 2 sources agree."""
    terms = {sector.name.lower(), sector.id.lower()}
    terms.update(symbol.split(":", 1)[-1].lower() for symbol in sector.symbols)

    expanded_terms = {token for term in tuple(terms) for token in _word_tokens(term)}
    terms.update(expanded_terms)
    matched: list[dict[str, Any]] = []
    sources: set[str] = set()
    for item in items:
        if str(item.get("badge", "")).upper() == "LOW":
            continue
        blob = " ".join(
            [
                str(item.get("title", "")),
                " ".join(str(value) for value in item.get("matched_keywords") or []),
                " ".join(str(value) for value in item.get("matched_tickers") or []),
            ]
        )
        if not (_word_tokens(blob) & terms):
            continue
        matched.append(item)
        sources.add(str(item.get("source", "")))
    if len(sources) < 2 or not matched:
        return {
            "used": False,
            "tone": 0.0,
            "sources": sorted(sources),
            "label": "keyword tone not used (needs 2 sources)",
            "headlines": [],
        }
    bullish = sum(1 for item in matched if str(item.get("sentiment")).upper() == "BULLISH")
    bearish = sum(1 for item in matched if str(item.get("sentiment")).upper() == "BEARISH")
    tone = (bullish - bearish) / len(matched)
    return {
        "used": True,
        "tone": round(tone, 3),
        "sources": sorted(sources),
        "label": "keyword tone, low confidence",
        "headlines": [
            {
                "title": str(item.get("title", "")),
                "source": str(item.get("source", "")),
                "published_at": str(item.get("published_at", "")),
                "link": str(item.get("link", "")),
                "sentiment": str(item.get("sentiment", "")),
            }
            for item in matched[:5]
        ],
    }


def rank_sectors(rows: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    """Percentile score, rank and BOOMING/LEADING badges for sectors with data."""
    usable = [row for row in rows if row["constituents"] > 0]
    if len(usable) < MIN_RANKED_SECTORS:
        return {
            "ranked": False,
            "sectors": rows,
            "state": "insufficient_data",
            "degraded_reason": (
                f"Only {len(usable)} of {len(rows)} sectors have data; "
                f"at least {MIN_RANKED_SECTORS} are needed to rank."
            ),
        }
    changes = [float(row["change_pct"]) for row in usable]
    breadths = [float(row["breadth_pct"]) for row in usable]
    strengths = [float(row["relative_strength_pct"]) for row in usable]
    for row in usable:
        momentum_rank = percentile_rank(changes, float(row["change_pct"]))
        breadth_rank = percentile_rank(breadths, float(row["breadth_pct"]))
        strength_rank = percentile_rank(strengths, float(row["relative_strength_pct"]))
        base = (momentum_rank + breadth_rank + strength_rank) / 3.0
        news = row["news"]
        if news.get("used"):
            score = (1.0 - NEWS_WEIGHT) * base + NEWS_WEIGHT * ((float(news["tone"]) + 1.0) / 2.0)
        else:
            score = base
        row["score"] = round(min(1.0, max(0.0, score)), 4)
        row["percentiles"] = {
            "momentum": round(momentum_rank, 4),
            "breadth": round(breadth_rank, 4),
            "relative_strength": round(strength_rank, 4),
        }
    ordered = sorted(usable, key=lambda row: (-float(row["score"]), row["name"]))
    for index, row in enumerate(ordered, start=1):
        row["rank"] = index
        breadth = float(row["breadth_pct"]) / 100.0
        badge = ""
        if (
            index <= 2
            and float(row["score"]) >= threshold
            and breadth >= 0.60
            and int(row["coverage"]) >= 3
        ):
            badge = "BOOMING"
        elif index <= max(2, math.ceil(len(ordered) * 0.25)) and float(row["score"]) >= 0.5:
            badge = "LEADING"
        row["badge"] = badge
    return {
        "ranked": True,
        "sectors": ordered,
        "state": "ok",
        "degraded_reason": "",
    }


@dataclass
class SectorBoard:
    """Single-flight, TTL-cached constituent aggregation for one NSE source."""

    config: SectorConfig
    fetch: Callable[[str], tuple[Candle, ...] | None]
    clock: Callable[[], float] = time.time
    news_provider: Callable[[], list[dict[str, Any]]] | None = None
    ttl: float = TTL_SECONDS
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _cached_at: float | None = field(default=None, init=False)
    _cache: dict[str, Any] | None = field(default=None, init=False, repr=False)

    def payload(self) -> dict[str, Any]:
        with self._lock:
            now = self.clock()
            if (
                self._cache is not None
                and self._cached_at is not None
                and now - self._cached_at < self.ttl
            ):
                return self._cache
            try:
                fresh = self._compute()
            except Exception:
                if self._cache is not None:
                    stale = dict(self._cache)
                    stale["stale"] = True
                    stale["degraded_reason"] = (
                        "A refresh failed; showing the last good sector board."
                    )
                    return stale
                raise
            self._cache = fresh
            self._cached_at = now
            return fresh

    def _compute(self) -> dict[str, Any]:
        news_items = list(self.news_provider() or []) if self.news_provider else []
        sectors: list[dict[str, Any]] = []
        rate_limited = False
        for sector in self.config.sectors:
            changes: list[float] = []
            contributors: list[dict[str, Any]] = []
            fresh = 0
            for symbol in sector.symbols:
                try:
                    candles = self.fetch(symbol)
                except Exception as exc:
                    if getattr(exc, "code", "") == "rate_limited":
                        rate_limited = True
                    candles = None
                if not candles:
                    continue
                clean, _ = filter_candle_sanity(candles)
                if not clean:
                    continue
                age = max(0.0, self.clock() - clean[-1].time)
                change = change_percent_detail(clean)
                if change.value is None:
                    continue
                if age <= FRESH_SECONDS:
                    fresh += 1
                changes.append(float(change.value))
                contributors.append({"symbol": symbol, "change_pct": round(float(change.value), 3)})
            if changes:
                median_change = _median(changes)
                breadth = sum(1 for value in changes if value > 0) / len(changes) * 100.0
                top = sorted(contributors, key=lambda row: -float(row["change_pct"]))[:3]
                sectors.append(
                    {
                        "id": sector.id,
                        "name": sector.name,
                        "change_pct": round(median_change, 3),
                        "breadth_pct": round(breadth, 1),
                        "relative_strength_pct": 0.0,
                        "coverage": fresh,
                        "constituents": len(changes),
                        "total": len(sector.symbols),
                        "score": 0.0,
                        "rank": None,
                        "badge": "",
                        "news": sector_news_tone(sector, news_items),
                        "evidence": {"top_contributors": top, "headlines": []},
                    }
                )
            else:
                sectors.append(
                    {
                        "id": sector.id,
                        "name": sector.name,
                        "change_pct": None,
                        "breadth_pct": None,
                        "relative_strength_pct": None,
                        "coverage": 0,
                        "constituents": 0,
                        "total": len(sector.symbols),
                        "score": None,
                        "rank": None,
                        "badge": "",
                        "news": {
                            "used": False,
                            "tone": 0.0,
                            "sources": [],
                            "label": "",
                            "headlines": [],
                        },
                        "evidence": {"top_contributors": [], "headlines": []},
                    }
                )
        benchmark = self._benchmark_change()
        if benchmark is not None:
            for row in sectors:
                if row["change_pct"] is not None:
                    row["relative_strength_pct"] = round(float(row["change_pct"]) - benchmark, 3)
        if rate_limited and self._cache is not None:
            raise _RateLimited
        result = rank_sectors(sectors, self.config.threshold)
        for row in result["sectors"]:
            if row["news"].get("headlines"):
                row["evidence"]["headlines"] = row["news"]["headlines"]
        return {
            "ok": True,
            "as_of": dt.datetime.fromtimestamp(self.clock(), tz=IST).strftime("%Y-%m-%d %H:%M:%S"),
            "config_as_of": self.config.as_of,
            "threshold": self.config.threshold,
            "sample_size": len([row for row in result["sectors"] if row["constituents"]]),
            "ranked": result["ranked"],
            "state": result["state"],
            "degraded_reason": result["degraded_reason"],
            "sectors": result["sectors"],
            "benchmark": {
                "label": "NIFTY 50",
                "change_pct": None if benchmark is None else round(benchmark, 3),
            },
            "news_weight": NEWS_WEIGHT,
            "method": (
                "Equal-weighted median change vs the previous session close; "
                "breadth is the share of constituents up. Rank is the mean "
                "percentile of momentum, breadth and relative strength."
            ),
            "notice": "Display-only. Keyword tone is low confidence and weighted <=15%.",
            "stale": False,
        }

    def _benchmark_change(self) -> float | None:
        benchmark_symbol = "NSE:NIFTY 50"
        try:
            candles = self.fetch(benchmark_symbol)
        except Exception:
            return None
        if not candles:
            return None
        clean, _ = filter_candle_sanity(candles)
        value = change_percent_detail(clean).value
        return None if value is None else float(value)


__all__ = [
    "MAX_SYMBOLS",
    "MIN_RANKED_SECTORS",
    "NEWS_WEIGHT",
    "Sector",
    "SectorBoard",
    "SectorConfig",
    "load_sector_config",
    "percentile_rank",
    "rank_sectors",
    "sector_news_tone",
]

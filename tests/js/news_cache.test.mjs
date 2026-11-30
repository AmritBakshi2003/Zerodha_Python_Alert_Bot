import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_RETENTION_DAYS,
  SEARCH_PRESETS,
  cacheKey,
  filterNews,
  mergeCache,
  normalizeRetention,
  pruneCache,
  retentionKey,
} from "../../src/kite_alerts/ui/static/news_cache.js";

const items = [
  {
    guid: "g1",
    region: "india",
    title: "Gold rates today near record high",
    source: "Economic Times",
    sentiment: "BULLISH",
    matched_keywords: ["gold"],
    matched_tickers: [],
    cached_at: "2026-11-30T10:00:00Z",
  },
  {
    guid: "g2",
    region: "world",
    title: "A new IPO opens for subscription",
    source: "Reuters",
    sentiment: "NEUTRAL",
    matched_keywords: ["IPO"],
    matched_tickers: [],
    cached_at: "2026-11-30T10:00:00Z",
  },
];

test("curated presets map to search terms, not URLs", () => {
  assert.deepEqual(SEARCH_PRESETS[0], { label: "Top gold news", term: "gold" });
  assert.ok(SEARCH_PRESETS.some((preset) => preset.term === "IPO"));
});

test("search is case-insensitive and scoped to the selected region", () => {
  assert.deepEqual(filterNews(items, "GOLD", "india").map((i) => i.guid), ["g1"]);
  assert.deepEqual(filterNews(items, "gold", "world"), []);
  assert.equal(filterNews(items, "", "world").length, 1);
  assert.deepEqual(filterNews(items, "reuters").map((i) => i.guid), ["g2"]);
});

test("retention is user defined with a safe default", () => {
  assert.equal(DEFAULT_RETENTION_DAYS, 30);
  assert.equal(normalizeRetention(90), 90);
  assert.equal(normalizeRetention(0), 30);
  assert.equal(normalizeRetention("bad"), 30);
});

test("cache is pruned by its own cached_at, not by the headline date", () => {
  const now = Date.parse("2026-11-30T10:00:00Z");
  assert.equal(pruneCache(items, 30, now).length, 2);
  assert.equal(pruneCache(items, 30, now + 31 * 86400000).length, 0);
});

test("cache merges by guid and keys are versioned per region", () => {
  assert.equal(mergeCache(items, [items[0]]).length, 2);
  assert.equal(cacheKey("india"), "kite-alerts-news-v1-india");
  assert.equal(retentionKey(), "kite-alerts-news-retention-days");
});

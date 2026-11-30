/* Pure helpers for the dashboard's browser-side news cache and curated search.
 *
 * No DOM and no storage here so Node's test runner can exercise the logic.
 * The cache only holds rows already returned by /api/news (current-month RSS
 * headlines); it is an offline read-through cache, never a second data source.
 */

/* Curated short-cuts shown beside the search box. A preset just fills the
 * search term; it never adds a URL or changes the fixed RSS allowlist. */
export const SEARCH_PRESETS = [
  { label: "Top gold news", term: "gold" },
  { label: "IPO news", term: "IPO" },
  { label: "RBI news", term: "RBI" },
  { label: "Market rally", term: "rally" },
  { label: "FII / DII", term: "FII" },
  { label: "Earnings", term: "earnings" },
  { label: "Inflation", term: "inflation" },
];

/* Days offered in Settings; the user can also type any positive number. */
export const RETENTION_PRESETS = [30, 60, 90];
export const DEFAULT_RETENTION_DAYS = 30;
export const CACHE_VERSION = 1;

export function cacheKey(region) {
  return "kite-alerts-news-v" + CACHE_VERSION + "-" + region;
}

export function retentionKey() {
  return "kite-alerts-news-retention-days";
}

export function normalizeRetention(value) {
  const days = Number(value);
  return Number.isFinite(days) && days > 0 ? Math.floor(days) : DEFAULT_RETENTION_DAYS;
}

export function filterNews(items, query, region) {
  const term = String(query || "").trim().toLowerCase();
  return (items || []).filter(function (item) {
    if (region && item.region && item.region !== region) {
      return false;
    }
    if (!term) {
      return true;
    }
    const haystack = [item.title, item.source, item.sentiment]
      .concat(item.matched_keywords || [], item.matched_tickers || [])
      .join(" ")
      .toLowerCase();
    return haystack.includes(term);
  });
}

export function pruneCache(items, retentionDays, now) {
  const cutoff = (Number(now) || Date.now()) - normalizeRetention(retentionDays) * 86400000;
  return (items || []).filter(function (item) {
    const stamp = Date.parse(item.cached_at || "");
    return Number.isFinite(stamp) && stamp >= cutoff;
  });
}

export function mergeCache(existing, fresh) {
  const byGuid = new Map();
  (existing || []).concat(fresh || []).forEach(function (item) {
    if (item && item.guid && !byGuid.has(item.guid)) {
      byGuid.set(item.guid, item);
    }
  });
  return Array.from(byGuid.values());
}

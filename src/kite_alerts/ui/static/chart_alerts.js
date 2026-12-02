/* Pure helpers for the chart page's alert strip. */

/** Opt-in model lanes appear under the market whose candles they evaluate. */
const MODEL_OF_SOURCE = { nse_delayed: "nse_model", crypto_showcase: "crypto_model" };

/** Normalise a bot alert into the labelled shape used by the chart strip. */
export function asChartAlert(item) {
  return {
    source: item.source || "kite_live",
    badge: item.badge || "LIVE",
    market: item.market || "NSE / Kite Connect",
    symbol: item.symbol || "",
    side: item.side || "",
    ts: item.ts || "",
    price: item.price,
    reasons: item.reasons || [],
    message: item.message || "",
  };
}

/** True UTC epoch second for a Lightweight Charts marker, or null if unparseable. */
export function markerEpoch(ts) {
  const text = String(ts || "").trim();
  if (!text) {
    return null;
  }
  const millis = /^\d+$/.test(text) ? Number(text) * 1000 : Date.parse(text);
  return Number.isFinite(millis) ? Math.floor(millis / 1000) : null;
}

/** Keep only alerts for the selected source and symbol, newest first.
 *
 * ``resolvedSource`` is the serving lane returned by ``/api/chart/alerts``: a
 * chart on ``nse_live`` without an Upstox token stores its rows under
 * ``nse_delayed``. Both labels (and their model lanes) must match here.
 */
export function alertsForSelection(items, source, symbol, resolvedSource) {
  if (!source || !symbol) {
    return [];
  }
  const lanes = new Set([source, resolvedSource].filter(Boolean));
  [...lanes].forEach(function (lane) {
    if (MODEL_OF_SOURCE[lane]) {
      lanes.add(MODEL_OF_SOURCE[lane]);
    }
  });
  return (items || [])
    .filter(function (item) {
      if (!item || item.symbol !== symbol) {
        return false;
      }
      if (lanes.has(item.source)) {
        return true;
      }
      return source === "kite_live" && item.badge === "LIVE";
    })
    .slice()
    .sort(function (left, right) {
      return String(right.ts || "").localeCompare(String(left.ts || ""));
    });
}

/** Current IST date as YYYY-MM-DD, for the "Today" counters. */
export function istDay(now) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now instanceof Date ? now : new Date());
}

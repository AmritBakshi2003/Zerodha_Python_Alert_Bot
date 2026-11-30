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

/** Keep only alerts for the selected source and symbol, newest first. */
export function alertsForSelection(items, source, symbol) {
  if (!source || !symbol) {
    return [];
  }
  return (items || [])
    .filter(function (item) {
      if (!item || item.symbol !== symbol) {
        return false;
      }
      if (item.source === source || item.source === MODEL_OF_SOURCE[source]) {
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

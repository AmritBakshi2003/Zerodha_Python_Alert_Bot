/* Pure helpers for the chart page's alert strip.
 *
 * The strip is a view of alerts for the CURRENT source + symbol only. Keeping
 * the selection logic here makes it testable in Node without a DOM and keeps
 * the backend untouched: the UI simply reads the labelled alert endpoints.
 */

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
      if (item.source === source) {
        return true;
      }
      return source === "kite_live" && item.badge === "LIVE";
    })
    .slice()
    .sort(function (left, right) {
      return String(right.ts || "").localeCompare(String(left.ts || ""));
    });
}

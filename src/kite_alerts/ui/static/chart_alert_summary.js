/* Formatting helpers for the chart page's contextual "Latest alerts" line. */

export function marketStateFor(sourceId, clock) {
  if (sourceId === "crypto_showcase") {
    return "Open (24×7)"; // crypto trades on weekends; no NSE calendar applies
  }
  const info = clock || {};
  const state = String(info.label || info.notice || info.state || "").trim();
  return state || "Market state unknown";
}

export function countToday(items, day) {
  let buys = 0;
  let sells = 0;
  (items || []).forEach(function (item) {
    if (!item || String(item.ts || "").slice(0, 10) !== day) {
      return;
    }
    if (item.side === "BUY") {
      buys += 1;
    } else if (item.side === "SELL") {
      sells += 1;
    }
  });
  return { buys: buys, sells: sells, total: buys + sells };
}

export function formatShortSummary(options) {
  const value = options || {};
  return (
    (value.alerts || 0) + " ALERTS · " +
    (value.sourceLabel || "Chart") + " / " + (value.symbol || "") +
    " · " + (value.marketState || "Market state unknown")
  );
}

export function formatAlertSummary(options) {
  const value = options || {};
  return (
    "Today: " + (value.buys || 0) + " BUY / " + (value.sells || 0) + " SELL" +
    " · " + (value.sourceLabel || "Chart") +
    " · " + (value.symbol || "") +
    " · " + (value.marketState || "Market state unknown") +
    " · Alerts: " + (value.alerts || 0)
  );
}

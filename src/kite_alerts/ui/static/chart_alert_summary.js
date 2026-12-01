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

/* --- M12: consolidated latest-alert line + collapsed indicator --- */

/** IST HH:MM for an epoch seconds/milliseconds value or ISO string. */
export function alertTimeIST(value) {
  const text = String(value || "").trim();
  if (!text) {
    return "";
  }
  let date;
  if (/^\d+$/.test(text)) {
    const numeric = Number(text);
    date = new Date(numeric > 100000000000 ? numeric : numeric * 1000);
  } else {
    date = new Date(text);
  }
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

/** Alert price as a plain decimal with exactly two fraction digits. */
export function alertPrice(value) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  return number.toFixed(2);
}

/**
 * One-line collapsed indicator: "Buy @ 60560.72  12:25" / "Sell @ ...".
 * The caller colours it through the latest alert's data-side attribute.
 */
export function formatLatestAlertIndicator(latestAlert) {
  if (!latestAlert) {
    return "";
  }
  const side = String(latestAlert.side || "").toUpperCase();
  if (side !== "BUY" && side !== "SELL") {
    return "";
  }
  const head = (side === "BUY" ? "Buy" : "Sell") + " @ " + alertPrice(latestAlert.price);
  const time = alertTimeIST(latestAlert.ts);
  return time ? head + "  " + time : head;
}

/**
 * Expanded single line for the "Latest alerts" panel (M12):
 * "Today: BTC 12:10 @ 60269.71  0 BUY / 0 SELL · Crypto showcase · BTC · Open (24×7)"
 */
export function formatLatestAlertLine(options) {
  const v = options || {};
  const latest = v.latestAlert;
  if (!latest || !latest.ts || latest.price == null) {
    return "No alerts yet for this chart.";
  }
  const time = alertTimeIST(latest.ts);
  const price = alertPrice(latest.price);
  const symbol = v.symbol || latest.symbol || "";
  const head = time ? symbol + " " + time + " @ " + price : symbol;
  return (
    "Today: " + head + "  " +
    (v.buys || 0) + " BUY / " + (v.sells || 0) + " SELL" +
    " · " + (v.sourceLabel || "Chart") +
    " · " + symbol +
    " · " + (v.marketState || "Market state unknown")
  );
}

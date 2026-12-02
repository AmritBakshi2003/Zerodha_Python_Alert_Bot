/* Formatting helpers for the chart page's contextual "Latest alerts" line. */

export function marketStateFor(sourceId, clock) {
  if (sourceId === "crypto_showcase") {
    return "Market open 24/7"; // crypto trades on weekends; no NSE calendar applies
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

/** Format price with ₹ symbol and commas (e.g., ₹61,209.18). */
export function formatPriceINR(value) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  // Use Indian numbering system (lakhs/crores) with 2 decimal places
  return "₹" + number.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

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

/** Alert price as a plain decimal with exactly two fraction digits (legacy). */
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
 * Collapsed summary line (shown next to "Latest alerts" heading):
 * "54 alerts today · Crypto (BTC) · Market open 24/7"
 */
export function formatShortSummary(options) {
  const v = options || {};
  const alerts = v.alerts || 0;
  const source = v.sourceLabel || "Chart";
  const symbol = v.symbol || "";
  const market = v.marketState || "Market state unknown";
  // Show symbol in parentheses next to source for clarity
  const sourceWithSymbol = symbol ? source + " (" + symbol + ")" : source;
  return alerts + " " + (alerts === 1 ? "alert" : "alerts") + " today · " + sourceWithSymbol + " · " + market;
}

/**
 * One-line collapsed indicator (inside <summary>, right-aligned):
 * "Latest: SELL @ ₹61,209.18 · 18:30 IST"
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
  const action = side === "BUY" ? "BUY" : "SELL";
  const price = formatPriceINR(latestAlert.price);
  const time = alertTimeIST(latestAlert.ts);
  const timePart = time ? " · " + time + " IST" : "";
  return "Latest: " + action + " @ " + price + timePart;
}

/**
 * Expanded single line for the "Latest alerts" panel:
 * "Today: 19 buys / 8 sells · Latest SELL @ ₹61,209.18 (18:30 IST) · Crypto (BTC) · Market open 24/7"
 */
export function formatLatestAlertLine(options) {
  const v = options || {};
  const latest = v.latestAlert;
  if (!latest || !latest.ts || latest.price == null) {
    return "No alerts yet for this chart.";
  }
  const time = alertTimeIST(latest.ts);
  const price = formatPriceINR(latest.price);
  const symbol = v.symbol || latest.symbol || "";
  const source = v.sourceLabel || "Chart";
  const market = v.marketState || "Market state unknown";
  const sourceWithSymbol = symbol ? source + " (" + symbol + ")" : source;
  const side = String(latest.side || "").toUpperCase();
  const action = side === "BUY" ? "BUY" : side === "SELL" ? "SELL" : "ALERT";
  const timePart = time ? " (" + time + " IST)" : "";
  const buys = v.buys || 0;
  const sells = v.sells || 0;
  return (
    "Today: " + buys + " " + (buys === 1 ? "buy" : "buys") + " / " +
    sells + " " + (sells === 1 ? "sell" : "sells") + " · " +
    "Latest " + action + " @ " + price + timePart + " · " +
    sourceWithSymbol + " · " + market
  );
}

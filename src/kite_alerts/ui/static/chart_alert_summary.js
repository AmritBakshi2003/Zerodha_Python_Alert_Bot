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

/** Extract IST HH:MM from an epoch-seconds number or ISO string. */
export function alertTimeIST(value) {
  const ts = typeof value === "number" ? value * 1000 : Date.parse(String(value || ""));
  if (isNaN(ts)) {
    return "--:--";
  }
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(ts));
}

/** Format price as a plain decimal with at most two fraction digits. */
export function alertPrice(value) {
  const n = Number(value);
  if (!isFinite(n)) {
    return "";
  }
  // Drop trailing zeros, keep at most 2 decimal places.
  const s = n.toFixed(2);
  return s.replace(/\.?0+$/, "");
}

/**
 * One-line collapsed indicator: "Buy @ 60560.72  12:25" / "Sell @ ..."
 * Designed to live inside <summary> so it stays visible when the panel is collapsed.
 * The caller should render it with style.color = side === "BUY" ? "#16a34a" : "#dc2626".
 */
export function formatLatestAlertIndicator(latestAlert) {
  if (!latestAlert || !latestAlert.ts || latestAlert.price == null) {
    return "";
  }
  const side = String(latestAlert.side || "").toUpperCase();
  const label = side === "BUY" ? "Buy" : side === "SELL" ? "Sell" : "Alert";
  return label + " @ " + alertPrice(latestAlert.price) + "  " + alertTimeIST(latestAlert.ts);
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
  const side = String(latest.side || "").toUpperCase();
  const action = side === "BUY" ? "Buy" : side === "SELL" ? "Sell" : "Alert";
  return (
    "Today: " + (v.symbol || "") + " " + time + " @ " + price + "  " +
    (v.buys || 0) + " BUY / " + (v.sells || 0) + " SELL" +
    " · " + (v.sourceLabel || "Chart") +
    " · " + (v.symbol || "") +
    " · " + (v.marketState || "Market state unknown")
  );
}

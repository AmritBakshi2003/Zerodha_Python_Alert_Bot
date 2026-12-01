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

/** IST HH:MM for an alert timestamp (epoch seconds or ISO), "" when unparseable. */
export function alertTimeIST(ts) {
  const text = String(ts || "").trim();
  if (!text) {
    return "";
  }
  let date;
  if (/^\d+$/.test(text)) {
    const seconds = Number(text);
    date = new Date(seconds > 100000000000 ? seconds : seconds * 1000);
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

/** Alert price as a plain decimal string with at most two fraction digits. */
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

/** One professional line for the expanded "Latest alerts" panel: latest alert only. */
export function formatLatestAlertLine(value) {
  const options = value || {};
  const latest = options.latest || {};
  const symbol = options.symbol || latest.symbol || "";
  const time = alertTimeIST(latest.ts);
  const head = time ? symbol + " " + time + " @ " + alertPrice(latest.price) : symbol;
  return (
    "Today: " + head +
    "  " + (options.buys || 0) + " BUY / " + (options.sells || 0) + " SELL" +
    " · " + (options.sourceLabel || "Chart") +
    " · " + symbol +
    " · " + (options.marketState || "Market state unknown")
  );
}

/** Small latest-action text for the right side of the panel: "Buy @ 60560.72  12:25". */
export function formatLatestAlertIndicator(value) {
  const options = value || {};
  const latest = options.latest || {};
  const side = String(latest.side || "").toUpperCase();
  if (side !== "BUY" && side !== "SELL") {
    return "";
  }
  const verb = side === "BUY" ? "Buy" : "Sell";
  const head = verb + " @ " + alertPrice(latest.price);
  const time = alertTimeIST(latest.ts);
  return time ? head + "  " + time : head;
}

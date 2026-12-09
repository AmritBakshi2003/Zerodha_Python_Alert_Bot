/* Pure helpers for the chart "new zone" (CH1).
 *
 * Everything here is side-effect free so Node's test runner can exercise it
 * without a DOM. Chart-zone rendering lives in ./chart_zone.js.
 */

export const PINS_KEY = "kiteAlertsChartPins";
export const GRID_LIMIT = 6;

const STATE_TEXT = {
  ok: "Range shown. Direction is not predicted.",
  opening: "First 15 minutes: the range is wide and still forming.",
  range_only: "Guardrails are mixed, so only the volatility range is shown.",
  choppy: "ADX is below 18 (choppy), so no directional lean is offered.",
  insufficient_data: "Not enough clean 5-minute candles yet.",
  market_closed: "NSE is closed. No live projection is drawn.",
  stale: "The provider is stale; this is the last known range.",
  unsupported: "End-of-day range not applicable — this market trades 24×7.",
  unavailable: "Not available right now.",
};

export function stateText(state) {
  return STATE_TEXT[String(state || "")] || "Waiting for data.";
}

export function formatPct(value, digits = 2) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  const sign = number > 0 ? "+" : "";
  return sign + number.toFixed(digits) + "%";
}

export function formatPriceValue(value) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  return number.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function rangeText(range) {
  if (!range || range.low === undefined || range.high === undefined) {
    return "—";
  }
  return formatPriceValue(range.low) + " – " + formatPriceValue(range.high);
}

export function remainingText(minutes) {
  const value = Number(minutes);
  if (!Number.isFinite(value) || value <= 0) {
    return "Session over";
  }
  const hours = Math.floor(value / 60);
  const mins = Math.round(value % 60);
  return hours ? hours + "h " + mins + "m left" : mins + "m left";
}

/** New pin order after toggling one symbol. Never exceeds `limit`. */
export function togglePin(pins, symbol, limit = GRID_LIMIT) {
  const current = Array.isArray(pins) ? pins.filter((item) => typeof item === "string") : [];
  if (current.indexOf(symbol) >= 0) {
    return current.filter((item) => item !== symbol);
  }
  if (current.length >= limit) {
    return current.slice();
  }
  return current.concat([symbol]);
}

/** Pinned cards first in pin order, then the server order, capped at 6. */
export function orderCards(cards, pins, limit = GRID_LIMIT) {
  const list = Array.isArray(cards) ? cards.slice() : [];
  const pinOrder = new Map();
  (Array.isArray(pins) ? pins : []).forEach((symbol, index) => {
    pinOrder.set(symbol, index);
  });
  list.sort((a, b) => {
    const aRank = pinOrder.has(a.symbol) ? pinOrder.get(a.symbol) : Infinity;
    const bRank = pinOrder.has(b.symbol) ? pinOrder.get(b.symbol) : Infinity;
    if (aRank !== bRank) {
      return aRank - bRank;
    }
    return 0;
  });
  return list.slice(0, limit);
}

export function isPinned(pins, symbol) {
  return (Array.isArray(pins) ? pins : []).indexOf(symbol) >= 0;
}

function finite(value) {
  return typeof value === "number" && Number.isFinite(value);
}

/**
 * Two-point cone geometry for the projection panel, in LWC UTCTimestamp
 * seconds. Returns null when there is no range or no time left to draw.
 */
export function conePoints(projection) {
  if (!projection || !projection.ranges) {
    return null;
  }
  const start = Math.floor(Number(projection.as_of_epoch));
  if (!Number.isFinite(start)) {
    return null;
  }
  const ranges = projection.ranges;
  const minutes = Number(ranges.remaining_minutes);
  if (!Number.isFinite(minutes) || minutes <= 0) {
    return null;
  }
  const end = start + Math.max(60, Math.round(minutes * 60));
  const current = Number(projection.current);
  if (!finite(current)) {
    return null;
  }
  const bands = [];
  ["80", "50"].forEach((key) => {
    const band = ranges[key];
    if (!band || !finite(band.low) || !finite(band.high)) {
      return;
    }
    bands.push({
      id: key,
      upper: [
        { time: start, value: current },
        { time: end, value: band.high },
      ],
      lower: [
        { time: start, value: current },
        { time: end, value: band.low },
      ],
    });
  });
  if (!bands.length) {
    return null;
  }
  return { start, end, current, bands };
}

export function tierLabel(projection) {
  if (!projection) {
    return "VOLATILITY RANGE (not a prediction)";
  }
  return String(projection.tier || "VOLATILITY RANGE (not a prediction)");
}

export function evidenceRows(insight) {
  return Array.isArray(insight && insight.evidence) ? insight.evidence : [];
}

export function degradedText(payload) {
  if (!payload) {
    return "";
  }
  return String(payload.degraded_reason || payload.message || "");
}

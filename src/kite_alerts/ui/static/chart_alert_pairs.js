/* Pure helpers for the chart page's "Enable alerts for this chart" toggle.
 *
 * A pair label is always "source:symbol" and the symbol may itself contain a
 * colon ("NSE:BANK NIFTY"), so labels must only ever be split on the FIRST
 * colon. Splitting on every colon silently produced the symbol "NSE", which
 * never matched the chart selection — the toggle then appeared to need
 * several clicks before it stuck.
 */

/** The lane that will actually serve *source* (mirrors the server fallback). */
export function resolveAlertSource(source) {
  return source === "nse_live" ? "nse_delayed" : source;
}

/** Split "source:symbol" on the first colon only; null when it is malformed. */
export function splitPairLabel(label) {
  const text = String(label || "");
  const at = text.indexOf(":");
  if (at <= 0 || at === text.length - 1) {
    return null;
  }
  return { source: text.slice(0, at), symbol: text.slice(at + 1) };
}

/**
 * Normalise `/api/alerts/sources`'s `pairs` payload.
 *
 * The server sends a list of "source:symbol" labels. Older/other shapes are
 * still accepted: `[{source, symbol}]` and `{source: symbol}`.
 */
export function parseAlertPairs(pairs) {
  const result = [];
  if (!pairs) {
    return result;
  }
  if (Array.isArray(pairs)) {
    pairs.forEach(function (entry) {
      if (typeof entry === "string") {
        const parsed = splitPairLabel(entry);
        if (parsed) {
          result.push(parsed);
        }
      } else if (entry && entry.source && entry.symbol) {
        result.push({ source: String(entry.source), symbol: String(entry.symbol) });
      }
    });
    return result;
  }
  if (typeof pairs === "object") {
    Object.keys(pairs).forEach(function (key) {
      const value = pairs[key];
      if (typeof value === "string") {
        result.push({ source: key, symbol: value });
        return;
      }
      const parsed = splitPairLabel(key);
      if (parsed) {
        result.push(parsed);
      }
    });
  }
  return result;
}

/** Whether *pairs* contains the given source+symbol (symbols case-blind). */
export function pairEnabled(pairs, source, symbol) {
  if (!symbol) {
    return false;
  }
  const wanted = String(symbol).toUpperCase();
  const resolved = resolveAlertSource(source);
  return (pairs || []).some(function (pair) {
    const sameSource = pair.source === source || pair.source === resolved;
    return sameSource && String(pair.symbol).toUpperCase() === wanted;
  });
}

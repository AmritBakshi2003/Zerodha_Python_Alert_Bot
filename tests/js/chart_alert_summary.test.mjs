import assert from "node:assert/strict";
import test from "node:test";

import {
  alertPrice,
  alertTimeIST,
  countToday,
  formatAlertSummary,
  formatLatestAlertIndicator,
  formatLatestAlertLine,
  formatShortSummary,
  marketStateFor,
} from "../../src/kite_alerts/ui/static/chart_alert_summary.js";

test("crypto is always open, NSE uses the platform clock label", () => {
  assert.equal(marketStateFor("crypto_showcase", { label: "Closed — weekend" }), "Open (24×7)");
  assert.equal(marketStateFor("nse_delayed", { label: "Closed — weekend" }), "Closed — weekend");
  assert.equal(marketStateFor("kite_live", { notice: "Holiday" }), "Holiday");
  assert.equal(marketStateFor("nse_delayed", {}), "Market state unknown");
});

test("counts only today's alerts", () => {
  const rows = [
    { side: "BUY", ts: "2026-11-29T10:00:00+05:30" },
    { side: "BUY", ts: "2026-11-29T11:00:00+05:30" },
    { side: "SELL", ts: "2026-11-29T12:00:00+05:30" },
    { side: "SELL", ts: "2026-11-28T12:00:00+05:30" },
  ];
  assert.deepEqual(countToday(rows, "2026-11-29"), { buys: 2, sells: 1, total: 3 });
  assert.deepEqual(countToday([], "2026-11-29"), { buys: 0, sells: 0, total: 0 });
});

test("collapsed summary is short; expanded detail carries the full context", () => {
  const short = formatShortSummary({
    sourceLabel: "Crypto showcase",
    symbol: "LTC/USD",
    marketState: "Open (24×7)",
    alerts: 0,
  });
  assert.equal(short, "0 ALERTS · Crypto showcase / LTC/USD · Open (24×7)");
  const full = formatAlertSummary({
    sourceLabel: "Crypto showcase",
    symbol: "LTC/USD",
    marketState: "Open (24×7)",
    buys: 0,
    sells: 0,
    alerts: 0,
  });
  assert.ok(full.length > short.length);
  assert.ok(full.startsWith("Today: 0 BUY / 0 SELL"));
});
test("summary names source, symbol, market state and counts", () => {
  const summary = formatAlertSummary({
    sourceLabel: "Crypto showcase",
    symbol: "LTC/USD",
    marketState: "Open (24×7)",
    buys: 0,
    sells: 0,
    alerts: 0,
  });
  assert.equal(
    summary,
    "Today: 0 BUY / 0 SELL · Crypto showcase · LTC/USD · Open (24×7) · Alerts: 0",
  );
  const nse = formatAlertSummary({
    sourceLabel: "Delayed NSE",
    symbol: "TITAN",
    marketState: "Closed — weekend",
    buys: 1,
    sells: 2,
    alerts: 3,
  });
  assert.equal(
    nse,
    "Today: 1 BUY / 2 SELL · Delayed NSE · TITAN · Closed — weekend · Alerts: 3",
  );
});

test("latest-alert formatting pins IST time and two-decimal prices", () => {
  const epoch = Math.floor(Date.parse("2026-11-29T06:05:00Z") / 1000);
  assert.equal(alertTimeIST("2026-11-29T06:05:00Z"), "11:35");
  assert.equal(alertTimeIST(epoch), "11:35");
  assert.equal(alertTimeIST(String(epoch)), "11:35");
  assert.equal(alertTimeIST(""), "");
  assert.equal(alertTimeIST("not-a-date"), "");
  assert.equal(alertPrice(60435.9412), "60435.94");
  assert.equal(alertPrice(100), "100.00");
  assert.equal(alertPrice(null), "—");
  assert.equal(alertPrice("not-a-price"), "—");
});

test("expanded latest-alert line keeps its context at professional precision", () => {
  const line = formatLatestAlertLine({
    symbol: "BTC",
    sourceLabel: "Crypto showcase",
    marketState: "Open (24×7)",
    buys: 0,
    sells: 1,
    latestAlert: { symbol: "BTC", ts: "2026-11-29T06:05:00Z", price: 60435.9412 },
  });
  assert.equal(
    line,
    "Today: BTC 11:35 @ 60435.94  0 BUY / 1 SELL · Crypto showcase · BTC · Open (24×7)",
  );
  const nse = formatLatestAlertLine({
    symbol: "NSE:TITAN",
    sourceLabel: "Delayed NSE",
    marketState: "Closed — weekend",
    buys: 1,
    sells: 2,
    latestAlert: { symbol: "NSE:TITAN", ts: "2026-11-29T06:05:00Z", price: 100 },
  });
  assert.equal(
    nse,
    "Today: NSE:TITAN 11:35 @ 100.00  1 BUY / 2 SELL · Delayed NSE · NSE:TITAN · Closed — weekend",
  );
  assert.equal(formatLatestAlertLine({}), "No alerts yet for this chart.");
});

test("latest alert indicator shows only a buy or sell and tolerates a bad clock", () => {
  assert.equal(
    formatLatestAlertIndicator({
      symbol: "BTC",
      side: "SELL",
      ts: "2026-11-29T06:05:00Z",
      price: 60435.9412,
    }),
    "Sell @ 60435.94  11:35",
  );
  assert.equal(
    formatLatestAlertIndicator({ side: "BUY", ts: "2026-11-29T06:05:00Z", price: 60560.72 }),
    "Buy @ 60560.72  11:35",
  );
  assert.equal(
    formatLatestAlertIndicator({ side: "BUY", ts: "not-a-date", price: 100 }),
    "Buy @ 100.00",
  );
  assert.equal(formatLatestAlertIndicator({ side: "HOLD", ts: "2026-11-29T06:05:00Z", price: 100 }), "");
  assert.equal(formatLatestAlertIndicator({}), "");
});

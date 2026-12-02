import assert from "node:assert/strict";
import test from "node:test";

import {
  alertPrice,
  alertTimeIST,
  countToday,
  formatLatestAlertIndicator,
  formatLatestAlertLine,
  formatPriceINR,
  formatShortSummary,
  marketStateFor,
} from "../../src/kite_alerts/ui/static/chart_alert_summary.js";

test("crypto is always open, NSE uses the platform clock label", () => {
  assert.equal(marketStateFor("crypto_showcase", { label: "Closed — weekend" }), "Market open 24/7");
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

test("collapsed summary is concise and readable", () => {
  const short = formatShortSummary({
    sourceLabel: "Crypto showcase",
    symbol: "BTC",
    marketState: "Market open 24/7",
    alerts: 54,
  });
  assert.equal(short, "54 alerts today · Crypto showcase (BTC) · Market open 24/7");
  const one = formatShortSummary({
    sourceLabel: "Delayed NSE",
    symbol: "NSE:TITAN",
    marketState: "Closed — weekend",
    alerts: 1,
  });
  assert.equal(one, "1 alert today · Delayed NSE (NSE:TITAN) · Closed — weekend");
});

test("latest-alert formatting pins IST time and INR prices", () => {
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
  // New INR formatting
  assert.equal(formatPriceINR(61209.18), "₹61,209.18");
  assert.equal(formatPriceINR(100), "₹100.00");
  assert.equal(formatPriceINR(null), "—");
});

test("expanded latest-alert line is clear and professional", () => {
  const line = formatLatestAlertLine({
    symbol: "BTC",
    sourceLabel: "Crypto showcase",
    marketState: "Market open 24/7",
    buys: 19,
    sells: 8,
    latestAlert: { symbol: "BTC", ts: "2026-11-29T06:05:00Z", price: 61209.18, side: "SELL" },
  });
  assert.equal(
    line,
    "Today: 19 buys / 8 sells · Latest SELL @ ₹61,209.18 (11:35 IST) · Crypto showcase (BTC) · Market open 24/7",
  );
  const nse = formatLatestAlertLine({
    symbol: "NSE:TITAN",
    sourceLabel: "Delayed NSE",
    marketState: "Closed — weekend",
    buys: 1,
    sells: 2,
    latestAlert: { symbol: "NSE:TITAN", ts: "2026-11-29T06:05:00Z", price: 100, side: "BUY" },
  });
  assert.equal(
    nse,
    "Today: 1 buy / 2 sells · Latest BUY @ ₹100.00 (11:35 IST) · Delayed NSE (NSE:TITAN) · Closed — weekend",
  );
  assert.equal(formatLatestAlertLine({}), "No alerts yet for this chart.");
});

test("latest alert indicator is concise with price and time", () => {
  assert.equal(
    formatLatestAlertIndicator({
      symbol: "BTC",
      side: "SELL",
      ts: "2026-11-29T06:05:00Z",
      price: 61209.18,
    }),
    "Latest: SELL @ ₹61,209.18 · 11:35 IST",
  );
  assert.equal(
    formatLatestAlertIndicator({ side: "BUY", ts: "2026-11-29T06:05:00Z", price: 60560.72 }),
    "Latest: BUY @ ₹60,560.72 · 11:35 IST",
  );
  assert.equal(
    formatLatestAlertIndicator({ side: "BUY", ts: "not-a-date", price: 100 }),
    "Latest: BUY @ ₹100.00",
  );
  assert.equal(formatLatestAlertIndicator({ side: "HOLD", ts: "2026-11-29T06:05:00Z", price: 100 }), "");
  assert.equal(formatLatestAlertIndicator({}), "");
});

import assert from "node:assert/strict";
import test from "node:test";

import {
  alertPrice,
  alertTimeIST,
  countToday,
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

test("short collapsed summary stays short", () => {
  const short = formatShortSummary({
    sourceLabel: "Crypto showcase",
    symbol: "LTC/USD",
    marketState: "Open (24×7)",
    alerts: 0,
  });
  assert.equal(short, "0 ALERTS · Crypto showcase / LTC/USD · Open (24×7)");
});

test("latest alert line pins IST time and price to professional precision", () => {
  assert.equal(alertTimeIST("2026-11-29T06:05:00Z"), "11:35");
  assert.equal(alertTimeIST(String(Math.floor(Date.parse("2026-11-29T06:05:00Z") / 1000))), "11:35");
  assert.equal(alertTimeIST(""), "");
  assert.equal(alertPrice(60435.9412), "60435.94");
  assert.equal(alertPrice(100), "100.00");
  assert.equal(alertPrice(null), "—");
});

test("expanded panel shows one latest-alert line, not a list of rows", () => {
  const line = formatLatestAlertLine({
    symbol: "BTC",
    sourceLabel: "Crypto showcase",
    marketState: "Open (24×7)",
    buys: 0,
    sells: 1,
    latest: { symbol: "BTC", ts: "2026-11-29T06:05:00Z", price: 60435.9412 },
  });
  assert.equal(
    line,
    "Today: BTC 11:35 @ 60435.94  0 BUY / 1 SELL · Crypto showcase · BTC · Open (24×7)",
  );
});

test("latest alert indicator shows only the latest buy or sell with price and time", () => {
  assert.equal(
    formatLatestAlertIndicator({
      symbol: "BTC",
      sourceLabel: "Crypto showcase",
      marketState: "Open (24×7)",
      buys: 0,
      sells: 1,
      latest: { symbol: "BTC", side: "SELL", ts: "2026-11-29T06:05:00Z", price: 60435.9412 },
    }),
    "Sell @ 60435.94  11:35",
  );
  assert.equal(
    formatLatestAlertIndicator({
      latest: { symbol: "BTC", side: "BUY", ts: "2026-11-29T06:05:00Z", price: 60560.72 },
    }),
    "Buy @ 60560.72  11:35",
  );
  assert.equal(formatLatestAlertIndicator({ latest: {} }), "");
  assert.equal(formatLatestAlertIndicator({}), "");
});

test("latest alert line works for every source and symbol combination", () => {
  const line = formatLatestAlertLine({
    symbol: "NSE:TITAN",
    sourceLabel: "Delayed NSE",
    marketState: "Closed — weekend",
    buys: 1,
    sells: 2,
    latest: { symbol: "NSE:TITAN", ts: "2026-11-29T06:05:00Z", price: 100 },
  });
  assert.equal(
    line,
    "Today: NSE:TITAN 11:35 @ 100.00  1 BUY / 2 SELL · Delayed NSE · NSE:TITAN · Closed — weekend",
  );
});

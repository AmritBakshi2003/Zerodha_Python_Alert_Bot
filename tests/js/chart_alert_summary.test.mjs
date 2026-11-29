import assert from "node:assert/strict";
import test from "node:test";

import {
  countToday,
  formatAlertSummary,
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

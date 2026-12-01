import assert from "node:assert/strict";
import test from "node:test";

import { alertsForSelection, asChartAlert, istDay, markerEpoch } from "../../src/kite_alerts/ui/static/chart_alerts.js";

const rows = [
  { source: "crypto_showcase", badge: "SHOWCASE", symbol: "BTC", side: "BUY", ts: "2026-11-29T10:00:00+05:30" },
  { source: "crypto_showcase", badge: "SHOWCASE", symbol: "ETH", side: "SELL", ts: "2026-11-29T10:05:00+05:30" },
  { source: "nse_delayed", badge: "DELAYED", symbol: "NSE:NIFTY 50", side: "BUY", ts: "2026-11-29T10:01:00+05:30" },
];

test("only the selected source and symbol survive", () => {
  assert.deepEqual(alertsForSelection(rows, "crypto_showcase", "BTC").map((r) => r.symbol), ["BTC"]);
  assert.deepEqual(alertsForSelection(rows, "nse_delayed", "NSE:NIFTY 50").map((r) => r.side), ["BUY"]);
  assert.deepEqual(alertsForSelection(rows, "crypto_showcase", "LTC"), []);
});

test("newest first", () => {
  const two = [
    { ...rows[0], ts: "2026-11-29T09:00:00+05:30" },
    { ...rows[0], ts: "2026-11-29T09:05:00+05:30" },
  ];
  assert.equal(alertsForSelection(two, "crypto_showcase", "BTC")[0].ts, "2026-11-29T09:05:00+05:30");
});

test("bot alerts are labelled live and filtered by symbol", () => {
  const row = asChartAlert({ symbol: "NSE:INFY", side: "BUY", ts: "2026-11-29T10:00:00+05:30" });
  assert.equal(row.badge, "LIVE");
  assert.equal(alertsForSelection([row], "kite_live", "NSE:INFY").length, 1);
  assert.equal(alertsForSelection([row], "kite_live", "NSE:TCS").length, 0);
});

test("opt-in model signals show under their underlying market, with their own badge", () => {
  const model = asChartAlert({ source: "nse_model", badge: "DELAYED-MODEL", symbol: "NSE:NIFTY 50", side: "BUY", ts: "2026-11-30T10:00:00+05:30" });
  assert.equal(alertsForSelection([model], "nse_delayed", "NSE:NIFTY 50").length, 1);
  assert.equal(alertsForSelection([model], "crypto_showcase", "NSE:NIFTY 50").length, 0);
  assert.equal(model.badge, "DELAYED-MODEL");
});

test("IST day is stable for the current counters", () => {
  assert.match(istDay(new Date("2026-11-29T04:30:00Z")), /^2026-11-29$/);
});

test("marker time is a true UTC epoch second, invalid timestamps are dropped", () => {
  assert.equal(
    markerEpoch("2026-11-29T10:00:00+05:30"),
    Math.floor(Date.parse("2026-11-29T04:30:00Z") / 1000),
  );
  assert.equal(markerEpoch("not a date"), null);
  assert.equal(markerEpoch(""), null);
});

test("a fallback lane's alerts stay visible under the chart's selected source", () => {
  const row = asChartAlert({
    source: "nse_delayed",
    badge: "DELAYED",
    symbol: "NSE:TEST",
    side: "BUY",
    ts: "2026-11-29T10:00:00+05:30",
  });
  assert.equal(alertsForSelection([row], "nse_live", "NSE:TEST").length, 0);
  assert.equal(alertsForSelection([row], "nse_live", "NSE:TEST", "nse_delayed").length, 1);
  assert.equal(alertsForSelection([row], "nse_live", "NSE:OTHER", "nse_delayed").length, 0);
});

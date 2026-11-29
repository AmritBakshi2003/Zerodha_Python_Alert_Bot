import assert from "node:assert/strict";
import test from "node:test";

import { alertsForSelection, asChartAlert } from "../../src/kite_alerts/ui/static/chart_alerts.js";

const rows = [
  {
    source: "crypto_showcase",
    badge: "SHOWCASE",
    symbol: "BTC",
    side: "BUY",
    ts: "2026-11-29T10:00:00+05:30",
    reasons: ["EMA cross"],
  },
  {
    source: "crypto_showcase",
    badge: "SHOWCASE",
    symbol: "ETH",
    side: "SELL",
    ts: "2026-11-29T10:05:00+05:30",
    reasons: ["RSI zone"],
  },
  {
    source: "nse_delayed",
    badge: "DELAYED",
    symbol: "NSE:NIFTY 50",
    side: "BUY",
    ts: "2026-11-29T10:01:00+05:30",
    reasons: ["MACD cross"],
  },
  {
    source: "nse_delayed",
    badge: "DELAYED",
    symbol: "NSE:RELIANCE",
    side: "SELL",
    ts: "2026-11-29T10:02:00+05:30",
    reasons: ["ORB"],
  },
];

test("only the selected source and symbol survive", () => {
  assert.deepEqual(
    alertsForSelection(rows, "crypto_showcase", "BTC").map((r) => r.symbol),
    ["BTC"],
  );
  assert.deepEqual(
    alertsForSelection(rows, "nse_delayed", "NSE:NIFTY 50").map((r) => r.reasons[0]),
    ["MACD cross"],
  );
  assert.deepEqual(alertsForSelection(rows, "nse_delayed", "NSE:UNKNOWN"), []);
});

test("newest alert first, independent of input order", () => {
  const two = [
    { ...rows[0], ts: "2026-11-29T09:00:00+05:30" },
    { ...rows[0], ts: "2026-11-29T09:05:00+05:30" },
  ];
  assert.deepEqual(
    alertsForSelection(two, "crypto_showcase", "BTC").map((r) => r.ts),
    ["2026-11-29T09:05:00+05:30", "2026-11-29T09:00:00+05:30"],
  );
});

test("bot alerts are labelled as live so kite live can be filtered", () => {
  const row = asChartAlert({
    symbol: "NSE:INFY",
    side: "BUY",
    ts: "2026-11-29T10:00:00+05:30",
    price: 100,
    reasons: ["EMA cross"],
    message: "BUY NSE:INFY @ 100.00",
  });
  assert.equal(row.source, "kite_live");
  assert.equal(row.badge, "LIVE");
  assert.equal(
    alertsForSelection([row], "kite_live", "NSE:INFY").length,
    1,
  );
  assert.equal(
    alertsForSelection([row], "kite_live", "NSE:TCS").length,
    0,
  );
});

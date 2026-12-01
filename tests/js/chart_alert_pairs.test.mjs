import assert from "node:assert/strict";
import test from "node:test";

import { pairEnabled, parseAlertPairs, resolveAlertSource, splitPairLabel } from "../../src/kite_alerts/ui/static/chart_alert_pairs.js";

test("a pair label splits on the first colon, never every colon", () => {
  assert.deepEqual(splitPairLabel("nse_delayed:NSE:BANK NIFTY"), {
    source: "nse_delayed",
    symbol: "NSE:BANK NIFTY",
  });
  assert.deepEqual(splitPairLabel("crypto_showcase:BTC"), {
    source: "crypto_showcase",
    symbol: "BTC",
  });
});

test("malformed labels are ignored", () => {
  assert.equal(splitPairLabel(""), null);
  assert.equal(splitPairLabel("nse_delayed"), null);
  assert.equal(splitPairLabel(":BTC"), null);
  assert.equal(splitPairLabel("nse_delayed:"), null);
});

test("the server's list form keeps every pair, including colon symbols", () => {
  const pairs = parseAlertPairs([
    "nse_delayed:NSE:BANK NIFTY",
    "nse_delayed:NSE:NIFTY 50",
    "crypto_showcase:BTC",
  ]);
  assert.deepEqual(pairs, [
    { source: "nse_delayed", symbol: "NSE:BANK NIFTY" },
    { source: "nse_delayed", symbol: "NSE:NIFTY 50" },
    { source: "crypto_showcase", symbol: "BTC" },
  ]);
});

test("two symbols under one source are not collapsed into one", () => {
  const pairs = parseAlertPairs(["nse_delayed:A", "nse_delayed:B"]);
  assert.deepEqual(pairs.map((p) => p.symbol), ["A", "B"]);
});

test("object and array shapes from older releases are still accepted", () => {
  assert.deepEqual(parseAlertPairs({ crypto_showcase: "BTC" }), [
    { source: "crypto_showcase", symbol: "BTC" },
  ]);
  assert.deepEqual(parseAlertPairs([{ source: "forex", symbol: "USDINR" }]), [
    { source: "forex", symbol: "USDINR" },
  ]);
  assert.deepEqual(parseAlertPairs(null), []);
});

test("enabling nse_live matches the nse_delayed lane the server resolves to", () => {
  assert.equal(resolveAlertSource("nse_live"), "nse_delayed");
  assert.equal(resolveAlertSource("forex"), "forex");
  const pairs = parseAlertPairs(["nse_delayed:NSE:BANK NIFTY"]);
  assert.equal(pairEnabled(pairs, "nse_live", "NSE:BANK NIFTY"), true);
  assert.equal(pairEnabled(pairs, "nse_delayed", "NSE:BANK NIFTY"), true);
  assert.equal(pairEnabled(pairs, "nse_delayed", "NSE:NIFTY 50"), false);
});

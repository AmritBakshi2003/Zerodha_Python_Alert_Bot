import assert from "node:assert/strict";
import test from "node:test";

import {
  conePoints,
  degradedText,
  formatPct,
  isPinned,
  orderCards,
  rangeText,
  remainingText,
  stateText,
  tierLabel,
  togglePin,
} from "../../src/kite_alerts/ui/static/chart_zone_model.js";

test("formatPct keeps a sign and handles missing data", () => {
  assert.equal(formatPct(1.234), "+1.23%");
  assert.equal(formatPct(-0.5), "-0.50%");
  assert.equal(formatPct(null), "—");
});

test("rangeText and remainingText are display only", () => {
  assert.equal(rangeText({ low: 100, high: 110 }), "100.00 – 110.00");
  assert.equal(rangeText(null), "—");
  assert.equal(remainingText(75), "1h 15m left");
  assert.equal(remainingText(0), "Session over");
});

test("stateText never calls the range a prediction", () => {
  for (const state of ["ok", "opening", "choppy", "stale", "unsupported"]) {
    assert.doesNotMatch(stateText(state), /is a prediction/i);
  }
  assert.match(stateText("ok"), /not predicted/i);
});

test("stateText('unsupported') is source-agnostic, not NSE-only", () => {
  const text = stateText("unsupported");
  assert.doesNotMatch(text, /NSE/i);
  assert.doesNotMatch(text, /sessions?/i);
  assert.match(text, /24.?×?7|end.of.day|not applicable/i);
});

test("togglePin adds, removes and respects the six-pin cap", () => {
  assert.deepEqual(togglePin([], "A"), ["A"]);
  assert.deepEqual(togglePin(["A", "B"], "A"), ["B"]);
  const full = ["A", "B", "C", "D", "E", "F"];
  assert.deepEqual(togglePin(full, "G"), full);
  assert.equal(isPinned(full, "F"), true);
  assert.equal(isPinned(full, "G"), false);
});

test("orderCards puts pinned symbols first and caps at six", () => {
  const cards = ["A", "B", "C", "D", "E", "F", "G"].map((symbol) => ({ symbol }));
  const ordered = orderCards(cards, ["D", "B"]);
  assert.deepEqual(
    ordered.map((card) => card.symbol),
    ["D", "B", "A", "C", "E", "F"]
  );
  assert.equal(ordered.length, 6);
});

test("conePoints builds two-point bands in epoch seconds", () => {
  const points = conePoints({
    current: 100,
    as_of_epoch: 1700000000,
    ranges: {
      remaining_minutes: 30,
      "80": { low: 98, high: 102 },
      "50": { low: 99, high: 101 },
    },
  });
  assert.equal(points.start, 1700000000);
  assert.equal(points.end, 1700000000 + 1800);
  assert.equal(points.bands.length, 2);
  assert.deepEqual(points.bands[0].upper[1], { time: points.end, value: 102 });
  assert.deepEqual(points.bands[1].lower[1], { time: points.end, value: 99 });
});

test("conePoints refuses to draw without a range or remaining time", () => {
  assert.equal(conePoints(null), null);
  assert.equal(
    conePoints({ current: 100, as_of_epoch: 1700000000, ranges: null }),
    null
  );
  assert.equal(
    conePoints({
      current: 100,
      as_of_epoch: 1700000000,
      ranges: { remaining_minutes: 0, "80": { low: 98, high: 102 } },
    }),
    null
  );
});

test("tier label and degraded text default honestly", () => {
  assert.equal(tierLabel(null), "VOLATILITY RANGE (not a prediction)");
  assert.equal(tierLabel({ tier: "MODEL ESTIMATE" }), "MODEL ESTIMATE");
  assert.equal(degradedText({ degraded_reason: "closed" }), "closed");
  assert.equal(degradedText(null), "");
});

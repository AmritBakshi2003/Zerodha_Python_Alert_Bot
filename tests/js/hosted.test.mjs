import assert from "node:assert/strict";
import test from "node:test";

import {
  HOSTED_BANNER_TEXT,
  HOSTED_ROUTES,
  HOSTED_SOURCE_ID,
  isHosted,
  navRouteVisible,
  preferredSource,
  shouldOpenLiveStream,
  shouldShowWatchlist,
  sourceAllowed,
} from "../../src/kite_alerts/ui/static/hosted.js";

test("only /api/about's hosted flag turns the read-only mode on", () => {
  assert.equal(isHosted(null), false);
  assert.equal(isHosted(undefined), false);
  assert.equal(isHosted({}), false);
  assert.equal(isHosted({ hosted: false }), false);
  assert.equal(isHosted({ hosted: "true" }), false);
  assert.equal(isHosted({ hosted: true }), true);
});

test("a hosted deployment defaults the chart to the offline demo replay", () => {
  assert.equal(preferredSource(true), "demo");
  assert.equal(preferredSource(true), HOSTED_SOURCE_ID);
  assert.equal(preferredSource(false), "nse_delayed");
});

test("only the demo source is offered in hosted mode", () => {
  assert.equal(sourceAllowed(true, "demo"), true);
  assert.equal(sourceAllowed(true, "nse_delayed"), false);
  assert.equal(sourceAllowed(true, "crypto_showcase"), false);
  assert.equal(sourceAllowed(true, "kite_live"), false);
  assert.equal(sourceAllowed(false, "nse_delayed"), true);
  assert.equal(sourceAllowed(false, "kite_live"), true);
});

test("the live websocket never opens on a hosted deployment", () => {
  assert.equal(shouldOpenLiveStream(false, "kite_live"), true);
  assert.equal(shouldOpenLiveStream(true, "kite_live"), false);
  assert.equal(shouldOpenLiveStream(true, "demo"), false);
});

test("the watchlist is hidden in hosted mode", () => {
  assert.equal(shouldShowWatchlist(false), true);
  assert.equal(shouldShowWatchlist(true), false);
});

test("hosted mode keeps the read-only nav routes and hides the writable ones", () => {
  for (const route of HOSTED_ROUTES) {
    assert.equal(navRouteVisible(true, route), true, route);
  }
  assert.deepEqual(HOSTED_ROUTES, ["chart", "dashboard", "practice", "alerts", "help"]);
  assert.equal(navRouteVisible(true, "settings"), false);
  assert.equal(navRouteVisible(true, "connect"), false);
  assert.equal(navRouteVisible(false, "settings"), true);
  assert.equal(navRouteVisible(false, "connect"), true);
});

test("the banner text says what a hosted deployment cannot do", () => {
  const text = HOSTED_BANNER_TEXT.toLowerCase();
  assert.match(text, /read-only/);
  assert.match(text, /disabled/);
  assert.match(text, /own pc/);
});
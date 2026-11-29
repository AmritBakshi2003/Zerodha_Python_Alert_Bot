import assert from "node:assert/strict";
import test from "node:test";

import { tipForAction, tipForField } from "../../src/kite_alerts/ui/static/tooltip.js";

test("field tooltip names the field and explains it", () => {
  assert.equal(
    tipForField({ key: "EMA_FAST", label: "Fast EMA", help: "Short moving average." }),
    "Fast EMA — Short moving average.",
  );
  assert.equal(tipForField({ label: "Only a label" }), "Only a label");
  assert.equal(tipForField({}), "");
});

test("action tooltips explain the common settings buttons", () => {
  const actions = {
    "settings-save": "Saves your changes to the settings file.",
    "settings-check": "Checks your settings without changing anything.",
    "telegram-find": "Asks Telegram which chat id belongs to your bot.",
    "test-alert-button": "Sends one labelled test alert through the channels you chose.",
  };
  for (const [id, expected] of Object.entries(actions)) {
    assert.equal(tipForAction(id), expected);
  }
  assert.equal(tipForAction("unknown-button"), "");
});

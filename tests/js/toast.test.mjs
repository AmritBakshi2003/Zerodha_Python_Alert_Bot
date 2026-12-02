/* Toast module exports verification — DOM tests live in Playwright. */

import { describe, it } from "node:test";
import assert from "node:assert/strict";

describe("toast.js exports", () => {
  it("exports notify and createToaster", async () => {
    const { notify, createToaster } = await import(
      "../../src/kite_alerts/ui/static/toast.js"
    );
    assert.equal(typeof notify, "function");
    assert.equal(typeof createToaster, "function");
  });

  it("createToaster returns a function", async () => {
    const { createToaster } = await import(
      "../../src/kite_alerts/ui/static/toast.js"
    );
    const toaster = createToaster("ok");
    assert.equal(typeof toaster, "function");
  });
});

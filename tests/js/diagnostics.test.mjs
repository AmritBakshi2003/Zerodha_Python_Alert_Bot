import assert from "node:assert/strict";
import test from "node:test";

import {
  ageSecondsFrom,
  deliverySummary,
  formatAge,
  formatBytes,
  formatGb,
  freshnessLevel,
  gaugeArc,
  gaugeNeedle,
  healthChecklist,
  healthSummary,
  pipelineStages,
  pipelineSummary,
  ringDash,
  sourceFreshness,
  sparklinePoints,
} from "../../src/kite_alerts/ui/static/diagnostics.js";

test("freshnessLevel buckets seconds into ok / warn / stale", () => {
  assert.equal(freshnessLevel(0), "ok");
  assert.equal(freshnessLevel(59), "ok");
  assert.equal(freshnessLevel(60), "warn");
  assert.equal(freshnessLevel(299), "warn");
  assert.equal(freshnessLevel(300), "stale");
  assert.equal(freshnessLevel(null), "unknown");
  assert.equal(freshnessLevel(undefined), "unknown");
  assert.equal(freshnessLevel(-5), "unknown");
  assert.equal(freshnessLevel("nope"), "unknown");
});

test("formatAge renders seconds, minutes, hours and days", () => {
  assert.equal(formatAge(42), "42s");
  assert.equal(formatAge(3 * 60), "3m");
  assert.equal(formatAge(2 * 3600), "2h");
  assert.equal(formatAge(4 * 86400), "4d");
  assert.equal(formatAge(null), "—");
});

test("ageSecondsFrom measures against a supplied now", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  assert.equal(ageSecondsFrom("2026-12-04T16:09:30+05:30", now), 30);
  assert.equal(ageSecondsFrom("2026-12-04T16:12:00+05:30", now), 0);
  assert.equal(ageSecondsFrom(null, now), null);
  assert.equal(ageSecondsFrom("not-a-date", now), null);
});

test("healthChecklist marks each check from the payload", () => {
  const healthy = healthChecklist({
    bot_running: true,
    source_worker_active: true,
    sources_active: ["crypto_showcase"],
    ui_store_available: true,
    notify_sources: ["telegram"],
    prediction_profiles: [],
  });
  assert.equal(healthy.length, 6);
  assert.equal(healthy.every((item) => item.ok), true);
  assert.deepEqual(
    healthy.map((item) => item.key),
    ["bot", "worker", "sources", "ui-store", "notify", "profiles"],
  );

  const broken = healthChecklist({
    bot_running: false,
    source_worker_active: false,
    sources_active: [],
    ui_store_available: false,
    notify_sources: [],
    prediction_profiles: ["nse"],
  });
  assert.equal(broken.every((item) => !item.ok), true);
  assert.equal(broken.find((item) => item.key === "bot").hint.includes("kite-alerts run"), true);
});

test("prediction profiles pass when disabled or wired to a model lane", () => {
  const disabled = healthChecklist({ prediction_profiles: [], sources_active: [] });
  assert.equal(disabled.find((item) => item.key === "profiles").ok, true);

  const unwired = healthChecklist({
    prediction_profiles: ["nse"],
    sources_active: ["crypto_showcase"],
  });
  assert.equal(unwired.find((item) => item.key === "profiles").ok, false);

  const wired = healthChecklist({
    prediction_profiles: ["nse"],
    sources_active: ["nse_model"],
  });
  assert.equal(wired.find((item) => item.key === "profiles").ok, true);
});

test("healthSummary counts passes and picks a level", () => {
  const items = [{ ok: true }, { ok: true }, { ok: false }];
  const summary = healthSummary(items);
  assert.equal(summary.passed, 2);
  assert.equal(summary.total, 3);
  assert.equal(summary.pct, 67);
  assert.equal(summary.level, "warn");
  assert.deepEqual(healthSummary([]), { passed: 0, total: 0, pct: 0, level: "error" });
  assert.equal(healthSummary([{ ok: true }]).level, "ok");
});

test("ringDash maps a percentage onto a circle", () => {
  const full = ringDash(100, 26);
  assert.equal(full.dashoffset, 0);
  assert.ok(Math.abs(full.circumference - 2 * Math.PI * 26) < 1e-9);

  const half = ringDash(50, 26);
  assert.ok(Math.abs(half.dashoffset - half.circumference / 2) < 1e-9);

  assert.equal(ringDash(-10, 26).dashoffset, 2 * Math.PI * 26);
});

test("sourceFreshness turns last-candle timestamps into age rows", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  const rows = sourceFreshness(
    {
      crypto_showcase: "2026-12-04T16:09:30+05:30",
      forex: "2026-12-04T16:00:00+05:30",
    },
    now,
  );
  assert.deepEqual(
    rows.map((row) => row.source),
    ["crypto_showcase", "forex"],
  );
  assert.equal(rows[0].level, "ok");
  assert.equal(rows[0].text, "30s");
  assert.equal(rows[1].level, "stale");
  assert.equal(rows[1].text, "10m");
  assert.deepEqual(sourceFreshness({}, now), []);
});

test("sparklinePoints maps values into a padded box", () => {
  // Two points: one at the floor, one at the ceiling.
  assert.equal(sparklinePoints([0, 10], { width: 120, height: 32, pad: 2 }), "2,30 118,2");
  // A flat series sits on the middle line rather than collapsing onto an edge.
  assert.equal(sparklinePoints([5, 5], { width: 120, height: 32, pad: 2 }), "2,16 118,16");
  // Empty and all-invalid series produce no polyline.
  assert.equal(sparklinePoints([], {}), "");
  assert.equal(sparklinePoints([null, undefined, NaN], {}), "");
  // Nulls are skipped, not plotted as zero.
  assert.equal(sparklinePoints([0, null, 10], { width: 120, height: 32, pad: 2 }), "2,30 118,2");
  // Out-of-range values clamp inside the box instead of overflowing it.
  const clamped = sparklinePoints([-100, 100], { width: 120, height: 32, pad: 2, min: 0, max: 10 });
  assert.equal(clamped, "2,30 118,2");
  // One point renders at the left padding.
  assert.equal(sparklinePoints([7], { width: 120, height: 32, pad: 2 }), "2,16");
  // Null bounds fall back to the data range instead of collapsing to zero.
  assert.equal(sparklinePoints([4, 8], { width: 120, height: 32, pad: 2, min: null, max: null }), "2,30 118,2");
  // Fixed bounds keep a small wobble small.
  const fixed = sparklinePoints([40, 42], { width: 120, height: 32, pad: 2, min: 0, max: 100 });
  assert.equal(fixed, "2,18.8 118,18.2");
});

test("formatBytes uses binary units and never invents a value", () => {
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(840), "840 B");
  assert.equal(formatBytes(1536), "1.5 KB");
  assert.equal(formatBytes(7340032), "7.0 MB");
  assert.equal(formatBytes(1610612736), "1.5 GB");
  assert.equal(formatBytes(null), "—");
  assert.equal(formatBytes(undefined), "—");
  assert.equal(formatBytes(-5), "—");
  assert.equal(formatBytes("nope"), "—");
});

test("formatGb keeps one decimal and blanks missing values", () => {
  assert.equal(formatGb(6.14), "6.1 GB");
  assert.equal(formatGb(16), "16.0 GB");
  assert.equal(formatGb(0), "0.0 GB");
  assert.equal(formatGb(null), "—");
  assert.equal(formatGb(Number.NaN), "—");
});

test("gaugeNeedle points left at 0, up at 0.5 and right at 1", () => {
  const left = gaugeNeedle(0, { cx: 80, cy: 84, length: 58 });
  assert.equal(left.angleDeg, -180);
  assert.equal(left.x, 22);
  assert.equal(left.y, 84);
  const middle = gaugeNeedle(0.5, { cx: 80, cy: 84, length: 58 });
  assert.equal(middle.angleDeg, -90);
  assert.equal(middle.x, 80);
  assert.equal(middle.y, 26);
  const right = gaugeNeedle(1, { cx: 80, cy: 84, length: 58 });
  assert.equal(right.angleDeg, 0);
  assert.equal(right.x, 138);
  assert.equal(right.y, 84);
});

test("gaugeNeedle clamps and defaults instead of producing NaN", () => {
  const high = gaugeNeedle(5, {});
  assert.equal(high.fraction, 1);
  assert.equal(high.x, 138);
  const low = gaugeNeedle(-2, {});
  assert.equal(low.fraction, 0);
  const junk = gaugeNeedle("nope", {});
  assert.equal(junk.fraction, 0);
  assert.equal(junk.x, 22);
});

test("gaugeArc fills the half circle from the left end", () => {
  const half = gaugeArc(0.5, 68);
  assert.equal(half.length, Math.PI * 68);
  assert.equal(half.dashoffset, -(Math.PI * 68) / 2);
  // Eco (0) is an empty track; Overclock (1) is a full one.
  assert.equal(gaugeArc(0, 68).dashoffset, 0);
  assert.equal(gaugeArc(1, 68).dashoffset, -Math.PI * 68);
  assert.equal(gaugeArc(9, 68).dashoffset, -Math.PI * 68);
  assert.equal(gaugeArc(0, undefined).length, Math.PI * 68);
});

test("deliverySummary reads the hub counters without inventing numbers", () => {
  const unknown = deliverySummary({ available: false, detail: "start the bot" });
  assert.equal(unknown.level, "unknown");
  assert.equal(unknown.pct, null);
  assert.equal(unknown.delivered, null);
  assert.equal(unknown.detail, "start the bot");

  const clean = deliverySummary({ available: true, sent: 12, failed: 0 });
  assert.equal(clean.level, "ok");
  assert.equal(clean.pct, 100);
  assert.equal(clean.attempted, 12);

  const mixed = deliverySummary({ available: true, sent: 9, failed: 3 });
  assert.equal(mixed.level, "warning");
  assert.equal(mixed.pct, 75);

  const lost = deliverySummary({ available: true, sent: 9, failed: 1, dead_letters: 2 });
  assert.equal(lost.level, "error");
  assert.ok(lost.verdict.includes("2"));

  const dropped = deliverySummary({ available: true, sent: 4, failed: 0, dropped: 3 });
  assert.equal(dropped.level, "warning");

  const idle = deliverySummary({ available: true, sent: 0, failed: 0, channels: ["console"] });
  assert.equal(idle.level, "idle");
  assert.equal(idle.pct, null);
  assert.ok(idle.detail.includes("console"));

  const junk = deliverySummary({ available: true, sent: "lots", failed: -1 });
  assert.equal(junk.attempted, null);
  assert.equal(junk.level, "idle");
});

test("pipelineStages reports every stage on its own", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  const healthy = pipelineStages(
    {
      sources_active: ["crypto_showcase"],
      source_worker_active: true,
      last_poll_ts: "2026-12-04T16:09:30+05:30",
      ui_store_available: true,
      notify_sources: ["telegram"],
      db: { bytes: 2048, wal_bytes: 0 },
      notification_health: { available: true, sent: 5, failed: 0, channels: ["telegram"] },
    },
    now,
  );
  assert.deepEqual(
    healthy.map((stage) => stage.id),
    ["feed", "evaluator", "store", "notifier"],
  );
  assert.deepEqual(
    healthy.map((stage) => stage.level),
    ["ok", "ok", "ok", "ok"],
  );
  assert.ok(healthy[0].detail.includes("30s ago"));
  assert.ok(healthy[2].detail.includes("2.0 KB"));

  const offline = pipelineStages(
    {
      sources_active: [],
      source_worker_active: false,
      last_poll_ts: null,
      ui_store_available: true,
      notify_sources: [],
      db: { bytes: 0, wal_bytes: 0 },
      notification_health: { available: false, detail: "start the bot" },
    },
    now,
  );
  assert.equal(offline[0].level, "error");
  assert.equal(offline[1].level, "error");
  assert.equal(offline[3].level, "error");

  const waiting = pipelineStages(
    {
      sources_active: ["forex"],
      source_worker_active: true,
      last_poll_ts: null,
      ui_store_available: true,
      notify_sources: ["console"],
      db: { bytes: null, wal_bytes: null },
      notification_health: { available: false },
    },
    now,
  );
  assert.equal(waiting[0].level, "warning");
  assert.ok(waiting[0].detail.includes("waiting"));
  assert.equal(waiting[2].level, "warning");
  assert.equal(waiting[3].level, "unknown");
  assert.equal(waiting[3].detail, "Needs the bot running");

  const noStore = pipelineStages(
    { sources_active: ["forex"], source_worker_active: true, ui_store_available: false },
    now,
  );
  assert.equal(noStore[2].level, "error");
});

test("pipelineStages colours the notifier from delivery health", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  const base = {
    sources_active: ["forex"],
    source_worker_active: true,
    ui_store_available: true,
    notify_sources: ["telegram"],
  };
  const failed = pipelineStages(
    { ...base, notification_health: { available: true, sent: 1, failed: 2 } },
    now,
  );
  assert.equal(failed[3].level, "warning");
  const lost = pipelineStages(
    { ...base, notification_health: { available: true, sent: 1, failed: 0, dead_letters: 1 } },
    now,
  );
  assert.equal(lost[3].level, "error");
  const idle = pipelineStages(
    { ...base, notification_health: { available: true, sent: 0, failed: 0 } },
    now,
  );
  assert.equal(idle[3].level, "ok");
  assert.equal(idle[3].detail, "No sends yet");
});

test("pipelineStages says when the store has not been created yet", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  const stages = pipelineStages(
    {
      sources_active: ["forex"],
      source_worker_active: true,
      ui_store_available: true,
      notify_sources: ["console"],
      db: { path_exists: false, bytes: 0, wal_bytes: 0 },
      notification_health: { available: true, sent: 1, failed: 0 },
    },
    now,
  );
  assert.equal(stages[2].level, "warning");
  assert.equal(stages[2].detail, "Not created yet");
});

test("pipelineStages trusts the bot's channel list when .env has none", () => {
  const now = Date.parse("2026-12-04T16:10:00+05:30");
  const stages = pipelineStages(
    {
      sources_active: ["forex"],
      source_worker_active: true,
      ui_store_available: true,
      notify_sources: [],
      db: { path_exists: true, bytes: 0, wal_bytes: 0 },
      notification_health: {
        available: true,
        sent: 3,
        failed: 0,
        channels: ["console", "telegram"],
      },
    },
    now,
  );
  assert.equal(stages[3].level, "ok");
  assert.equal(stages[3].detail, "100% delivered");
});

test("pipelineSummary answers the collapsed row in one line", () => {
  const allOk = pipelineSummary([
    { level: "ok" },
    { level: "ok" },
    { level: "ok" },
    { level: "ok" },
  ]);
  assert.equal(allOk.level, "ok");
  assert.equal(allOk.total, 4);
  assert.equal(allOk.ok, 4);
  assert.equal(allOk.text, "All 4 stages ok");

  const mixed = pipelineSummary([
    { level: "ok" },
    { level: "ok" },
    { level: "ok" },
    { level: "error" },
  ]);
  assert.equal(mixed.level, "error");
  assert.equal(mixed.text, "1 error");

  const plural = pipelineSummary([
    { level: "warning" },
    { level: "warning" },
    { level: "ok" },
    { level: "ok" },
  ]);
  assert.equal(plural.level, "warning");
  assert.equal(plural.text, "2 warnings");

  const unknown = pipelineSummary([{ level: "ok" }, { level: "unknown" }]);
  assert.equal(unknown.level, "unknown");
  assert.equal(unknown.text, "1 unknown");

  const worst = pipelineSummary([{ level: "unknown" }, { level: "warning" }, { level: "error" }]);
  assert.equal(worst.level, "error");
  assert.equal(worst.text, "1 error · 1 warning · 1 unknown");

  const empty = pipelineSummary([]);
  assert.equal(empty.level, "unknown");
  assert.equal(empty.text, "No stages yet");
  assert.equal(pipelineSummary(null).text, "No stages yet");
});

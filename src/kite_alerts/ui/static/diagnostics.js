/* Pure helpers for the Diagnostics panel.
 *
 * Nothing here touches the DOM, so tests/js can import the module under Node.
 * The panel derives its health ring, source freshness and checklist from these
 * functions; app.js only builds elements and sets textContent.
 */

/** Bucket an age in seconds into ok / warn / stale / unknown. */
export function freshnessLevel(ageSeconds) {
  if (ageSeconds === null || ageSeconds === undefined) {
    return "unknown";
  }
  const age = Number(ageSeconds);
  if (!Number.isFinite(age) || age < 0) {
    return "unknown";
  }
  if (age < 60) {
    return "ok";
  }
  if (age < 300) {
    return "warn";
  }
  return "stale";
}

/** Human age: 42s, 3m, 2h, 4d. Unknown reads as an em dash. */
export function formatAge(ageSeconds) {
  if (freshnessLevel(ageSeconds) === "unknown") {
    return "—";
  }
  const age = Math.max(0, Math.floor(Number(ageSeconds)));
  if (age < 60) {
    return age + "s";
  }
  if (age < 3600) {
    return Math.floor(age / 60) + "m";
  }
  if (age < 86400) {
    return Math.floor(age / 3600) + "h";
  }
  return Math.floor(age / 86400) + "d";
}

/** Seconds between an ISO timestamp and nowMs (Date.now()); null if invalid. */
export function ageSecondsFrom(iso, nowMs) {
  if (!iso) {
    return null;
  }
  const then = Date.parse(iso);
  const now = Number(nowMs);
  if (Number.isNaN(then) || !Number.isFinite(now)) {
    return null;
  }
  return Math.max(0, Math.round((now - then) / 1000));
}

/**
 * Pass/fail checklist derived from the diagnostics payload.
 * Each item is { key, label, ok, hint }.
 */
export function healthChecklist(data) {
  const d = data || {};
  const active = Array.isArray(d.sources_active) ? d.sources_active : [];
  const profiles = Array.isArray(d.prediction_profiles) ? d.prediction_profiles : [];
  const notify = Array.isArray(d.notify_sources) ? d.notify_sources : [];
  const items = [];
  const add = (key, label, ok, hint) =>
    items.push({ key, label, ok: Boolean(ok), hint: hint || "" });

  add(
    "bot",
    "Bot process running",
    d.bot_running,
    d.bot_running ? "" : "Start it with kite-alerts run.",
  );
  add(
    "worker",
    "Alert worker polling",
    d.source_worker_active,
    d.source_worker_active ? "" : "Open a chart and enable alerts for a symbol.",
  );
  add(
    "sources",
    "At least one alert source opted in",
    active.length > 0,
    active.length > 0 ? "" : "Choose sources under Settings → Alert sources.",
  );
  add(
    "ui-store",
    "Labelled alert store available",
    d.ui_store_available,
    d.ui_store_available ? "" : "The display-only alert store could not be opened.",
  );
  add(
    "notify",
    "Notification channel configured",
    notify.length > 0,
    notify.length > 0 ? "" : "Add Telegram or Slack under Settings.",
  );
  add(
    "profiles",
    "Prediction profiles wired",
    profiles.length === 0 || active.some((source) => String(source).endsWith("_model")),
    profiles.length === 0 ? "" : "Profiles are enabled but no model lane is on.",
  );
  return items;
}

/** Summarise a checklist into pass counts, a percentage and a level. */
export function healthSummary(items) {
  const list = Array.isArray(items) ? items : [];
  const total = list.length;
  const passed = list.filter((item) => item.ok).length;
  const pct = total === 0 ? 0 : Math.round((passed / total) * 100);
  let level = "error";
  if (pct >= 100) {
    level = "ok";
  } else if (pct >= 60) {
    level = "warn";
  }
  return { passed, total, pct, level };
}

/** Stroke geometry for the health ring (an SVG circle with radius). */
export function ringDash(pct, radius) {
  const r = Number(radius) || 26;
  const circumference = 2 * Math.PI * r;
  const clamped = Math.min(100, Math.max(0, Number(pct) || 0));
  const filled = (clamped / 100) * circumference;
  return { circumference, dashoffset: circumference - filled };
}

/** Freshness rows from last_candle_ts, newest source names first alphabetically. */
export function sourceFreshness(lastCandleTs, nowMs) {
  const map = lastCandleTs || {};
  return Object.keys(map)
    .sort()
    .map((source) => {
      const age = ageSecondsFrom(map[source], nowMs);
      return {
        source,
        lastTs: map[source],
        ageSeconds: age,
        level: freshnessLevel(age),
        text: formatAge(age),
      };
    });
}

/**
 * SVG `points` for a numeric series inside a width x height box.
 *
 * Non-finite values are skipped (a gap in the data is not a fake zero), the
 * axis is padded so the stroke never clips, and a flat line sits in the middle.
 * Returns "" for an empty series so the caller can hide the polyline.
 */
export function sparklinePoints(values, options) {
  const opts = options || {};
  const width = Number(opts.width) || 120;
  const height = Number(opts.height) || 32;
  const pad = Number.isFinite(Number(opts.pad)) ? Number(opts.pad) : 2;
  const nums = (values || [])
    .map((value) => (value === null || value === undefined ? NaN : Number(value)))
    .filter((value) => Number.isFinite(value));
  if (!nums.length) {
    return "";
  }
  let lo =
    opts.min !== null && opts.min !== undefined && Number.isFinite(Number(opts.min))
      ? Number(opts.min)
      : Math.min(...nums);
  let hi =
    opts.max !== null && opts.max !== undefined && Number.isFinite(Number(opts.max))
      ? Number(opts.max)
      : Math.max(...nums);
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) {
    const middle = Number.isFinite(lo) ? lo : 0;
    lo = middle - 1;
    hi = middle + 1;
  }
  const innerWidth = Math.max(1, width - pad * 2);
  const innerHeight = Math.max(1, height - pad * 2);
  const step = nums.length > 1 ? innerWidth / (nums.length - 1) : 0;
  return nums
    .map((value, index) => {
      const x = pad + step * index;
      const ratio = Math.min(1, Math.max(0, (value - lo) / (hi - lo)));
      const y = pad + innerHeight - ratio * innerHeight;
      return Math.round(x * 10) / 10 + "," + Math.round(y * 10) / 10;
    })
    .join(" ");
}

/** `840` -> `840 B`, `1536` -> `1.5 KB`, `7340032` -> `7.0 MB`. Null -> an em dash. */
export function formatBytes(value) {
  if (value === null || value === undefined) {
    return "—";
  }
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return Math.round(bytes) + " B";
  }
  const units = ["KB", "MB", "GB", "TB"];
  let scaled = bytes / 1024;
  let unit = 0;
  while (scaled >= 1024 && unit < units.length - 1) {
    scaled /= 1024;
    unit += 1;
  }
  return scaled.toFixed(1) + " " + units[unit];
}

/** `6.14` -> `6.1 GB`; null or non-finite -> an em dash. */
export function formatGb(value) {
  if (value === null || value === undefined) {
    return "—";
  }
  const gb = Number(value);
  if (!Number.isFinite(gb)) {
    return "—";
  }
  return gb.toFixed(1) + " GB";
}

/**
 * Needle tip for a 180° gauge: fraction 0 points left, 0.5 straight up and 1
 * points right. Returns the tip plus the angle, so the caller never repeats the
 * trigonometry.
 */
export function gaugeNeedle(fraction, options) {
  const opts = options || {};
  const cx = Number.isFinite(Number(opts.cx)) ? Number(opts.cx) : 80;
  const cy = Number.isFinite(Number(opts.cy)) ? Number(opts.cy) : 84;
  const length = Number.isFinite(Number(opts.length)) ? Number(opts.length) : 58;
  const clamped = Math.min(1, Math.max(0, Number(fraction) || 0));
  const angleDeg = -180 + clamped * 180;
  const radians = angleDeg * (Math.PI / 180);
  return {
    fraction: clamped,
    angleDeg,
    x: Math.round((cx + Math.cos(radians) * length) * 10) / 10,
    y: Math.round((cy + Math.sin(radians) * length) * 10) / 10,
  };
}

/**
 * Stroke geometry for the gauge track (an upper half circle of `radius`).
 *
 * `dashoffset` fills the arc **from its start** (the left end, where Eco sits)
 * towards Overclock: a negative offset slides the dash forward, so 0.1 lights
 * the leftmost tenth instead of a sliver at the right. The path in the markup
 * is drawn left to right (`M 12 84 A 68 68 0 0 1 148 84`).
 */
export function gaugeArc(fraction, radius) {
  const r = Number.isFinite(Number(radius)) ? Number(radius) : 68;
  const length = Math.PI * r;
  const clamped = Math.min(1, Math.max(0, Number(fraction) || 0));
  return { length, dashoffset: clamped === 0 ? 0 : -length * clamped };
}

/** A non-negative integer from JSON, or null when it is not one. */
function asCount(value) {
  const num = Number(value);
  if (!Number.isFinite(num) || num < 0) {
    return null;
  }
  return Math.round(num);
}

/**
 * Delivery health from the bot's hub counters.
 *
 * The dashboard never invents a number: when the bot cannot report,
 * `available` is false, every count is null and `detail` carries the reason, so
 * the donut shows "unknown" instead of a reassuring green zero.
 */
export function deliverySummary(health) {
  const h = health || {};
  const channels = Array.isArray(h.channels) ? h.channels.map(String) : [];
  if (h.available !== true) {
    return {
      available: false,
      level: "unknown",
      pct: null,
      verdict: "Delivery unknown",
      detail: h.detail || "",
      delivered: null,
      failed: null,
      deadLetters: null,
      dropped: null,
      queueDepth: null,
      attempted: null,
      channels: channels,
    };
  }
  const delivered = asCount(h.sent);
  const failed = asCount(h.failed);
  const deadLetters = asCount(h.dead_letters);
  const dropped = asCount(h.dropped);
  const queueDepth = asCount(h.queue_depth);
  const attempted = delivered === null || failed === null ? null : delivered + failed;
  const pct = attempted ? Math.round((delivered / attempted) * 100) : null;
  const base = {
    available: true,
    pct: pct,
    delivered: delivered,
    failed: failed,
    deadLetters: deadLetters,
    dropped: dropped,
    queueDepth: queueDepth,
    attempted: attempted,
    channels: channels,
  };
  if (deadLetters) {
    return {
      ...base,
      level: "error",
      verdict: deadLetters + " alert(s) lost",
      detail:
        "The dead-letter queue holds " +
        deadLetters +
        ". Check the notifier credentials in the bot's log.",
    };
  }
  if (failed) {
    return {
      ...base,
      level: "warning",
      verdict: failed + " failed send(s)",
      detail: (delivered || 0) + " delivered · " + failed + " failed",
    };
  }
  if (dropped) {
    return {
      ...base,
      level: "warning",
      verdict: dropped + " dropped",
      detail: "The hub queue was full; slow channels drop messages.",
    };
  }
  if (!attempted) {
    return {
      ...base,
      level: "idle",
      verdict: "No sends yet",
      detail: channels.length
        ? "Watching " + channels.join(", ") + "."
        : "The bot reports no notifier channel.",
    };
  }
  return {
    ...base,
    level: "ok",
    verdict: pct + "% delivered",
    detail: delivered + " of " + attempted + " sends succeeded",
  };
}

/**
 * The four pipeline stages as rows: Feed -> Evaluator -> Alert store -> Notifier.
 *
 * Each stage carries its own level so the UI never paints the whole pipeline
 * green because one end is healthy. `nowMs` keeps the poll age deterministic in
 * tests; pass `Date.now()` in the app.
 */
export function pipelineStages(diag, nowMs) {
  const d = diag || {};
  const sources = Array.isArray(d.sources_active) ? d.sources_active : [];
  const notify = Array.isArray(d.notify_sources) ? d.notify_sources : [];
  const pollAge = ageSecondsFrom(d.last_poll_ts, nowMs);
  const delivery = deliverySummary(d.notification_health);
  const stages = [];

  let feed = { id: "feed", label: "Feed", level: "ok", detail: "" };
  if (!sources.length && !d.source_worker_active) {
    feed = { ...feed, level: "error", detail: "No source opted in" };
  } else if (pollAge === null) {
    feed = {
      ...feed,
      level: "warning",
      detail: sources.length + " source(s) · waiting for the first poll",
    };
  } else {
    feed = { ...feed, detail: sources.length + " source(s) · " + formatAge(pollAge) + " ago" };
  }
  stages.push(feed);

  let evaluator = { id: "evaluator", label: "Evaluator", level: "ok", detail: "Worker active" };
  if (!d.source_worker_active) {
    evaluator = {
      ...evaluator,
      level: sources.length ? "warning" : "error",
      detail: sources.length ? "Worker not running" : "Nothing to evaluate",
    };
  }
  stages.push(evaluator);

  const db = d.db || {};
  let store = { id: "store", label: "Alert store", level: "ok", detail: "" };
  if (!d.ui_store_available) {
    store = { ...store, level: "error", detail: "Labelled store unavailable" };
  } else if (db.path_exists === false) {
    store = { ...store, level: "warning", detail: "Not created yet" };
  } else if (db.bytes === null || db.bytes === undefined) {
    store = { ...store, level: "warning", detail: "Size unknown" };
  } else {
    store = {
      ...store,
      detail: formatBytes(db.bytes) + (db.wal_bytes ? " · WAL " + formatBytes(db.wal_bytes) : ""),
    };
  }
  stages.push(store);

  let notifier = { id: "notifier", label: "Notifier", level: "unknown", detail: "" };
  const channels = notify.length ? notify : delivery.channels;
  if (!channels.length) {
    notifier = { ...notifier, level: "error", detail: "No channel configured" };
  } else if (!delivery.available) {
    notifier = { ...notifier, detail: "Needs the bot running" };
  } else if (delivery.level === "error" || delivery.level === "warning") {
    notifier = { ...notifier, level: delivery.level, detail: delivery.verdict };
  } else if (delivery.level === "idle") {
    notifier = { ...notifier, level: "ok", detail: "No sends yet" };
  } else {
    notifier = { ...notifier, level: "ok", detail: delivery.verdict };
  }
  stages.push(notifier);
  return stages;
}

/**
 * One-line summary of the pipeline for the collapsed row.
 *
 * The worst level wins (error > warning > unknown) so the closed row cannot
 * look calm while a stage is broken. Counts are never hidden: a reader sees
 * "1 error · 1 warning" instead of a vague "needs attention".
 */
export function pipelineSummary(stages) {
  const list = Array.isArray(stages) ? stages : [];
  const counts = { ok: 0, warning: 0, error: 0, unknown: 0 };
  list.forEach((stage) => {
    const level = stage && counts[stage.level] !== undefined ? stage.level : "unknown";
    counts[level] += 1;
  });
  const total = list.length;
  if (!total) {
    return { ...counts, total, level: "unknown", text: "No stages yet" };
  }
  if (!counts.error && !counts.warning && !counts.unknown) {
    return { ...counts, total, level: "ok", text: "All " + total + " stages ok" };
  }
  const parts = [];
  if (counts.error) {
    parts.push(counts.error + (counts.error === 1 ? " error" : " errors"));
  }
  if (counts.warning) {
    parts.push(counts.warning + (counts.warning === 1 ? " warning" : " warnings"));
  }
  if (counts.unknown) {
    parts.push(counts.unknown + " unknown");
  }
  let level = "unknown";
  if (counts.error) {
    level = "error";
  } else if (counts.warning) {
    level = "warning";
  }
  return { ...counts, total, level, text: parts.join(" · ") };
}

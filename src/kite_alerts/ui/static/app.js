/* Kite Alerts dashboard: sidebar, hash router and the read-only pages.
 *
 * Vanilla ES modules, no build step, no external requests. Every piece of text
 * from the API is written with textContent from ./dom.js.
 */

import { alertRow, api, byId, clear, formatTimestamp, make, reasonText, show } from "./dom.js";
import { notify } from "./toast.js";
import { initConnect, onShowConnect } from "./connect.js";
import { initPractice, onShowPractice } from "./practice.js";
import { initSettings, onShowSettings } from "./settings.js";
import { onShowChart } from "./chart.js";
import { HOSTED_BANNER_TEXT, isHosted, navRouteVisible } from "./hosted.js";
import {
  SEARCH_PRESETS,
  cacheKey,
  clampNewsPage,
  filterNews,
  mergeCache,
  newsPageWindow,
  newsTotalPages,
  normalizeRetention,
  pruneCache,
  retentionKey,
} from "./news_cache.js";
import {
  deliverySummary,
  formatBytes,
  formatGb,
  gaugeArc,
  gaugeNeedle,
  healthChecklist,
  healthSummary,
  pipelineStages,
  pipelineSummary,
  ringDash,
  sourceFreshness,
  sparklinePoints,
} from "./diagnostics.js";

const ROUTES = ["chart", "dashboard", "practice", "alerts", "settings", "connect", "help"];
const TITLES = {
  chart: "Chart",
  dashboard: "Dashboard",
  practice: "Practice",
  alerts: "Alerts",
  settings: "Settings",
  connect: "Connect",
  help: "Help",
};

const historyState = { page: 1, pages: 1, symbol: "", side: "", source: "" };
const HISTORY_PAGE_SIZE = 10;

let dashboardTimer = null;
let practiceStarted = false;
let settingsStarted = false;
let connectStarted = false;
let aboutLoaded = false;
let hostedMode = false;
let notifySources = [];
let seenAlertKeys = new Set();
let botRunning = false;
let botAlertsPage = 1;
let botAlertsPages = 1;
let marketSignalPage = 1;
let marketSignalPages = 1;
let newsPage = 1;
let newsTotal = 0;
const marketSignalState = { source: "", symbol: "", side: "" };
let marketSignalSources = [];

/* ------------------------------------------------------------------ router */

function currentRoute() {
  const raw = window.location.hash.replace(/^#\/?/, "");
  return ROUTES.indexOf(raw) >= 0 ? raw : "chart";
}

function setChip(configured, connected) {
  const chip = byId("connection-chip");
  const label = byId("connection-chip-text");
  chip.dataset.state = connected ? "on" : "off";
  if (connected) {
    label.textContent = "Kite: connected";
  } else if (configured) {
    label.textContent = "Kite: token needed";
  } else {
    label.textContent = "Kite: not connected";
  }
}

/* The connection slot alternates between Kite and Upstox every 10 seconds.
 * Both chips occupy the same position; CSS cross-fades the active one. */
let connectionChipTimer = null;
let activeConnectionChip = "kite";

function startConnectionChipRotation() {
  stopConnectionChipRotation();
  connectionChipTimer = window.setInterval(function () {
    if (document.hidden) {
      return;
    }
    const kite = byId("connection-chip");
    const upstox = byId("upstox-chip");
    if (!kite || !upstox) {
      return;
    }
    activeConnectionChip = activeConnectionChip === "kite" ? "upstox" : "kite";
    kite.classList.toggle("is-active", activeConnectionChip === "kite");
    upstox.classList.toggle("is-active", activeConnectionChip === "upstox");
  }, 10000);
}

function stopConnectionChipRotation() {
  if (connectionChipTimer !== null) {
    window.clearInterval(connectionChipTimer);
    connectionChipTimer = null;
  }
}

function startDashboardTimer() {
  stopDashboardTimer();
  dashboardTimer = window.setInterval(function () {
    if (currentRoute() === "dashboard" && !document.hidden) {
      refreshStatus();
      refreshBotAlerts();
      refreshMarketSignals();
      refreshNews();
      refreshDiagnostics();
      refreshDashboardHero();
    }
  }, 5000);
}

function stopDashboardTimer() {
  if (dashboardTimer !== null) {
    window.clearInterval(dashboardTimer);
    dashboardTimer = null;
  }
}

/* Host vitals: a 2 s poll while the dashboard is visible, buffered in the
 * browser so the four sparklines need no server-side history or thread. */
const VITALS_POINTS = 120;
const VITALS_SERIES = { cpu: [], ram: [], latency: [], store: [] };
let vitalsTimer = null;

function pushVital(key, value) {
  const series = VITALS_SERIES[key];
  if (!series || value === null || value === undefined) {
    return;
  }
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return;
  }
  series.push(numeric);
  if (series.length > VITALS_POINTS) {
    series.splice(0, series.length - VITALS_POINTS);
  }
}

async function refreshVitals() {
  const started = typeof performance !== "undefined" ? performance.now() : 0;
  try {
    const data = await api("/api/diagnostics/vitals");
    const finished = typeof performance !== "undefined" ? performance.now() : 0;
    const latency = Math.max(0, Math.round(finished - started));
    pushVital("cpu", data.cpu_pct);
    pushVital("ram", data.ram_used_gb);
    pushVital("store", data.db_bytes);
    pushVital("latency", latency);
    renderVitals(data, latency);
  } catch (error) {
    console.debug("Vitals refresh failed:", error);
  }
}

function setVital(key, text, detail, hidden, range) {
  const value = byId("vital-" + key + "-value");
  if (value) {
    value.textContent = text;
    value.classList.toggle("is-muted", Boolean(hidden));
  }
  const sub = byId("vital-" + key + "-detail");
  if (sub) {
    sub.textContent = detail || "";
  }
  const spark = byId("vital-" + key + "-spark");
  if (spark) {
    const series = VITALS_SERIES[key];
    const bounds = range || {};
    spark.setAttribute(
      "points",
      series && series.length > 1
        ? sparklinePoints(series, {
            width: 120,
            height: 32,
            min: bounds.min,
            max: bounds.max,
          })
        : "",
    );
  }
}

function renderVitals(data, latency) {
  const body = data || {};
  const available = body.available !== false;
  // Fixed axes keep a 1 % wobble from looking like a cliff; the sparkline is a
  // trend line, not an auto-zoomed microscope.
  const ramMax = Number(body.ram_total_gb) > 0 ? Number(body.ram_total_gb) : null;
  const storeMax = Math.max(1024 * 1024, ...(VITALS_SERIES.store.length ? VITALS_SERIES.store : [0]));
  setVital(
    "cpu",
    available && body.cpu_pct !== null && body.cpu_pct !== undefined
      ? Math.round(body.cpu_pct) + "%"
      : "unavailable",
    available && body.threads ? body.threads + " threads" : "",
    !available || body.cpu_pct === null || body.cpu_pct === undefined,
    { min: 0, max: 100 },
  );
  setVital(
    "ram",
    available ? formatGb(body.ram_used_gb) + " / " + formatGb(body.ram_total_gb) : "unavailable",
    available ? formatGb(body.ram_free_gb) + " free" : "",
    !available,
    { min: 0, max: ramMax },
  );
  setVital(
    "latency",
    latency + " ms",
    "diagnostics round-trip",
    latency > 1500,
    { min: 0, max: 250 },
  );
  const walDetail =
    body.wal_bytes === null || body.wal_bytes === undefined
      ? ""
      : "WAL " + formatBytes(body.wal_bytes);
  setVital(
    "store",
    formatBytes(body.db_bytes),
    walDetail,
    body.db_bytes === null || body.db_bytes === undefined,
    { min: 0, max: storeMax },
  );
  const note = byId("diagnostics-vitals-note");
  if (note) {
    note.textContent = available ? "" : body.detail || "";
  }
  renderComputeProfile(body.compute_profile);
}

/* Auto-Overclock panel. Read-only: the bot does not consume this profile yet,
 * so the card says "preview" rather than pretending it is live state. */
const COMPUTE_KNOBS = [
  ["scan_interval_seconds", "Scan every", (v) => v + " s"],
  ["max_symbols", "Max symbols", (v) => String(v)],
  ["n_trees", "Trees", (v) => String(v)],
  ["monte_carlo_paths", "MC paths", (v) => String(v)],
  ["confidence_threshold", "Threshold", (v) => Number(v).toFixed(2)],
];

function renderComputeProfile(profile) {
  const badge = byId("compute-profile-badge");
  const reason = byId("compute-profile-reason");
  const note = byId("compute-profile-note");
  const knobs = byId("compute-profile-knobs");
  const gauge = byId("compute-profile-gauge");
  const value = byId("compute-gauge-value");
  const needle = byId("compute-gauge-needle");
  if (!badge || !reason || !knobs) {
    return;
  }
  const data = profile || null;
  if (!data) {
    badge.textContent = "unavailable";
    badge.className = "diagnostics-compute-badge";
    reason.textContent = "Host vitals are unavailable, so no profile can be derived.";
    knobs.replaceChildren();
    if (note) {
      note.textContent = "";
    }
    if (value) {
      value.setAttribute("stroke-dasharray", "0 999");
    }
    if (needle) {
      needle.style.transform = "rotate(0deg)";
    }
    if (gauge) {
      gauge.setAttribute("aria-label", "Compute profile unavailable");
    }
    return;
  }
  const fraction = Math.min(1, Math.max(0, Number(data.fraction) || 0));
  badge.textContent = data.label || data.name || "—";
  badge.className = "diagnostics-compute-badge is-" + (data.name || "eco");
  reason.textContent = data.reason || data.description || "";
  if (note) {
    note.textContent = data.consumed_by_bot === false ? data.note || "" : "";
  }
  const arc = gaugeArc(fraction, 68);
  if (value) {
    value.setAttribute("stroke-dasharray", arc.length.toFixed(1) + " 999");
    value.setAttribute("stroke-dashoffset", arc.dashoffset.toFixed(1));
  }
  const tip = gaugeNeedle(fraction, { cx: 80, cy: 84, length: 58 });
  if (needle) {
    needle.style.transform = "rotate(" + (tip.fraction * 180).toFixed(1) + "deg)";
  }
  if (gauge) {
    gauge.setAttribute("aria-label", "Compute profile: " + (data.label || data.name));
  }
  const values = data.knobs || {};
  const rows = [];
  COMPUTE_KNOBS.forEach(function (entry) {
    if (values[entry[0]] === undefined || values[entry[0]] === null) {
      return;
    }
    const wrap = make("div");
    const dt = make("dt", "", entry[1]);
    const dd = make("dd", "", entry[2](values[entry[0]]));
    wrap.append(dt, dd);
    rows.push(wrap);
  });
  knobs.replaceChildren(...rows);
}

function startVitalsTimer() {
  stopVitalsTimer();
  refreshVitals();
  vitalsTimer = window.setInterval(function () {
    if (currentRoute() === "dashboard" && !document.hidden) {
      refreshVitals();
    }
  }, 2000);
}

function stopVitalsTimer() {
  if (vitalsTimer !== null) {
    window.clearInterval(vitalsTimer);
    vitalsTimer = null;
  }
}

function showPage(route, focus) {
  // Save scroll position of current page before switching
  const currentPage = document.querySelector("[data-page]:not([hidden])");
  if (currentPage) {
    sessionStorage.setItem("scrollPos-" + currentPage.dataset.page, window.scrollY.toString());
  }
  
  // Get saved scroll position for next page
  const savedScroll = sessionStorage.getItem("scrollPos-" + route);
  
  // Hide all pages, show the target page (original simple logic for test compatibility)
  document.querySelectorAll("[data-page]").forEach(function (section) {
    section.hidden = section.dataset.page !== route;
  });
  
  // Add transition classes for smooth page transitions
  const nextPage = document.querySelector("[data-page='" + route + "']");
  if (nextPage) {
    nextPage.classList.add("is-entering");
    requestAnimationFrame(function () {
      nextPage.classList.remove("is-entering");
    });
  }
  
  document.querySelectorAll(".side-nav a").forEach(function (link) {
    if (link.dataset.route === route) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
  
  byId("topbar-title").textContent = TITLES[route];
  document.title = "Kite Alerts — " + TITLES[route];
  
  // Restore scroll position or scroll to top
  if (savedScroll) {
    window.scrollTo(0, parseInt(savedScroll, 10));
  } else {
    window.scrollTo(0, 0);
  }

  if (route === "dashboard") {
    refreshStatus();
    refreshBotAlerts();
    refreshMarketSignals();
    refreshNews();
    refreshDiagnostics();
    refreshDashboardHero();
    startDashboardTimer();
    startVitalsTimer();
  } else {
    stopDashboardTimer();
    stopVitalsTimer();
  }

  if (route === "chart") {
    onShowChart();
  }
  if (route === "alerts") {
    loadHistory(historyState.page);
    loadInsights();
  }
  if (route === "help") {
    loadAbout(true);
  }
  if (route === "practice") {
    if (!practiceStarted) {
      practiceStarted = true;
      initPractice();
    }
    onShowPractice();
  }
  if (route === "settings") {
    if (!settingsStarted) {
      settingsStarted = true;
      initSettings();
    }
    onShowSettings();
  }
  if (route === "connect") {
    if (!connectStarted) {
      connectStarted = true;
      initConnect();
    }
    onShowConnect();
  }
  if (focus) {
    byId("main").focus();
  }
}

function routeChange() {
  const route = currentRoute();
  if (hostedMode && !navRouteVisible(true, route)) {
    // A bookmarked /#/settings on a read-only deployment: send the reader to a
    // page that actually works instead of showing dead controls.
    window.location.hash = "#/chart";
    return;
  }
  showPage(route, true);
}

/* ------------------------------------------------------------- hosted mode */

function applyHostedMode(data) {
  if (!isHosted(data)) {
    return;
  }
  hostedMode = true;
  document.body.classList.add("is-hosted");
  const text = byId("hosted-banner-text");
  if (text) {
    text.textContent = HOSTED_BANNER_TEXT;
  }
  show(byId("hosted-banner"), true);
  document.querySelectorAll(".side-nav a").forEach(function (link) {
    if (!navRouteVisible(true, link.dataset.route)) {
      link.parentElement.hidden = true;
    }
  });
}

/* --------------------------------------------------------------- dashboard */

function setStatus(running, label, detail, checked) {
  const card = byId("bot-alerts-tile");
  if (card) {
    card.classList.toggle("is-running", running);
    card.classList.toggle("is-stopped", !running);
  }
  byId("bot-status-label").textContent = label;
  byId("bot-status-detail").textContent = detail;
  byId("bot-status-checked").textContent = checked;
  const dot = byId("bot-status-dot");
  // Green when the bot process is running (CSS: [data-state="running"] -> --buy),
  // red when stopped (--sell). Title mirrors the state for hover/clarity.
  dot.setAttribute("data-state", running ? "running" : "stopped");
  dot.title = running ? "Bot running" : "Bot not running";
  // Navbar pill shows bot state only — connection chips handle Kite/Upstox.
  const navText = byId("navbar-status-text");
  if (navText) {
    navText.textContent = running ? "Bot: online" : "Bot: offline";
  }
  const navPill = byId("navbar-status-pill");
  const navDot = navPill ? navPill.querySelector(".status-pill-dot") : null;
  if (navDot) {
    navDot.classList.toggle("is-live", running);
  }
}

function renderStatus(data) {
  const status = data.status || {};
  const running = Boolean(status.running);
  const checked = status.checked_at ? "Last checked at " + status.checked_at : "";
  setStatus(
    running,
    status.label || (running ? "Bot running" : "Bot not running"),
    status.detail || "",
    checked,
  );
  botRunning = running;
  const botArea = byId("bot-alerts-area");
  if (botArea) {
    botArea.classList.toggle("is-off", !running);
    botArea.dataset.state = running ? "running" : "stopped";
  }
  const botState = byId("bot-alerts-state");
  if (botState) {
    botState.textContent = running
      ? "The bot is running. Newest bot alerts first."
      : "The bot is not running.";
  }
  show(byId("bot-alerts-stopped"), !running);
  const feedEmpty = byId("feed-empty");
  const feed = byId("alert-feed");
  if (feedEmpty && feed && !feed.querySelectorAll(".bot-alert-row").length && !feedEmpty.hidden) {
    feedEmpty.textContent = running
      ? "No bot alerts yet — they will appear here after the bot fires one."
      : "The bot is not running, so no new bot alerts will arrive. Start `kite-alerts run`.";
  }
  const today = data.today || {};
  byId("count-buys").textContent = String(today.buys || 0);
  byId("count-sells").textContent = String(today.sells || 0);
  byId("counts-date").textContent = today.date ? "Date " + today.date + " (IST)" : "";
  const delivery = data.status && data.status.notifications;
  const warning = byId("notification-warning");
  if (warning) {
    const failed = delivery ? Number(delivery.failed || 0) : 0;
    const dead = delivery ? Number(delivery.dead_letters || 0) : 0;
    if (failed || dead) {
      warning.textContent =
        "Some alerts could not be delivered: " + failed + " failed, " + dead +
        " kept for review. Check your notification settings and the bot's logs.";
      show(warning, true);
    } else {
      show(warning, false);
    }
  }
}

async function refreshStatus() {
  try {
    renderStatus(await api("/api/status"));
  } catch (error) {
    setStatus(
      false,
      "Dashboard not responding",
      "The dashboard's own server did not answer. Reload this page, or restart `kite-alerts ui`.",
      "",
    );
  }
}

/* Bot alerts tile: read-only alerts delivered to the connected apps. --------- */

const BOT_ALERTS_MAX = 5;

function botAlertRow(item) {
  // Compact box with major info only: SELL · BTC · 15:05 · @ 55266.63.
  // The delivery channel stays in the tooltip so the box stays clean.
  const li = document.createElement("li");
  li.className = "bot-alert-row";
  const side = (item.side || "").toLowerCase();
  li.appendChild(make("span", "badge " + (side === "buy" ? "buy" : "sell"), item.side));
  li.appendChild(make("span", "bot-alert-symbol", item.symbol));
  li.appendChild(make("span", "bot-alert-time", item.time || formatTimestamp(item.ts).slice(11)));
  li.appendChild(make("span", "bot-alert-price", "@ " + Number(item.price).toFixed(2)));
  const channels = (item.channels || []).filter(Boolean);
  li.title = channels.length
    ? "Delivered to " + channels.join(", ")
    : item.delivered ? "Delivered" : "Not delivered";
  return li;
}

function renderBotAlerts(data) {
  const feed = byId("alert-feed");
  // Keep the #feed-empty placeholder node; remove only real alert rows.
  Array.prototype.slice.call(feed.querySelectorAll(".bot-alert-row")).forEach(function (row) {
    row.remove();
  });
  const items = (data.items || []).slice(0, BOT_ALERTS_MAX);
  const empty = byId("feed-empty");
  show(empty, items.length === 0);
  if (!items.length) {
    empty.textContent = botRunning
      ? "No bot alerts yet — they will appear here after the bot fires one."
      : "The bot is not running, so no new bot alerts will arrive. Start `kite-alerts run`.";
  }
  // Newest → oldest (history already sorts by ts DESC).
  items.forEach(function (item) {
    feed.appendChild(botAlertRow(item));
  });
  botAlertsPages = Math.max(1, Number(data.pages || 1));
  botAlertsPage = Math.max(1, Number(data.page || botAlertsPage));
}

async function loadBotAlerts() {
  const params = new URLSearchParams();
  params.set("source", "kite_live");
  params.set("page", "1");
  params.set("page_size", String(BOT_ALERTS_MAX));
  try {
    renderBotAlerts(await api("/api/alerts/history?" + params.toString()));
  } catch (error) {
    const feed = byId("alert-feed");
    Array.prototype.slice.call(feed.querySelectorAll(".bot-alert-row")).forEach(function (row) {
      row.remove();
    });
    const empty = byId("feed-empty");
    show(empty, true);
    empty.textContent = error.message;
  }
}
async function refreshBotAlerts() {
  await loadBotAlerts();
}

/* Area 2: labelled market signals. Never merged with the bot lane. ----------- */

function marketSignalQuery() {
  const params = new URLSearchParams();
  params.set("limit", "10");
  params.set("offset", String((marketSignalPage - 1) * 10));
  if (marketSignalState.source) {
    params.set("source", marketSignalState.source);
  }
  if (marketSignalState.symbol) {
    params.set("symbol", marketSignalState.symbol);
  }
  if (marketSignalState.side) {
    params.set("side", marketSignalState.side);
  }
  return "/api/ui-alerts/today?" + params.toString();
}

function populateMarketSignalSources(sources) {
  const select = byId("market-signal-source");
  if (!select) {
    return;
  }
  const selected = marketSignalState.source;
  clear(select);
  const all = make("option", null, "All sources");
  all.value = "";
  select.appendChild(all);
  sources.forEach(function (source) {
    const option = make("option", null, source.label + " (" + source.badge + ")");
    option.value = source.id;
    select.appendChild(option);
  });
  select.value = sources.some(function (source) {
    return source.id === selected;
  }) ? selected : "";
  marketSignalState.source = select.value;
}

function populateMarketSignalSymbols(symbols) {
  const select = byId("market-signal-symbol");
  if (!select) {
    return;
  }
  const existing = Array.prototype.map.call(select.options, function (option) {
    return option.value;
  }).slice(1);
  const same = existing.length === symbols.length && existing.every(function (value, index) {
    return value === symbols[index];
  });
  if (same) {
    return;
  }
  const selected = marketSignalState.symbol;
  clear(select);
  const all = make("option", null, "All symbols");
  all.value = "";
  select.appendChild(all);
  symbols.forEach(function (symbol) {
    const option = make("option", null, symbol);
    option.value = symbol;
    select.appendChild(option);
  });
  select.value = symbols.indexOf(selected) >= 0 ? selected : "";
  marketSignalState.symbol = select.value;
}

function renderMarketSignals(data) {
  const feed = byId("market-signal-feed");
  clear(feed);
  const items = data.items || [];
  const empty = byId("market-signals-empty");
  show(empty, items.length === 0);
  if (!items.length) {
    empty.textContent = data.message || "No market signals yet today.";
  }
  items.forEach(function (item) {
    feed.appendChild(alertRow(item));
  });
  marketSignalSources = data.sources || [];
  populateMarketSignalSources(marketSignalSources);
  populateMarketSignalSymbols(data.symbols || []);
  const total = Number(data.total || items.length);
  marketSignalPages = Math.max(1, Math.ceil(total / 10));
  marketSignalPage = Math.max(1, Number(data.offset != null ? Math.floor(data.offset / 10) + 1 : marketSignalPage));
  const pageLabel = byId("market-signals-page");
  if (pageLabel) {
    pageLabel.textContent = "Page " + marketSignalPage + " of " + marketSignalPages;
  }
  const prev = byId("market-signals-prev");
  const next = byId("market-signals-next");
  if (prev) { prev.disabled = marketSignalPage <= 1; }
  if (next) { next.disabled = marketSignalPage >= marketSignalPages; }
}

async function refreshMarketSignals() {
  try {
    const data = await api(marketSignalQuery());
    renderMarketSignals(data);
    const items = data.items || [];
    for (const item of items) {
      if (notifySources.indexOf(item.source) >= 0 && !seenAlertKeys.has(item.dedup_key)) {
        const toast = byId("alert-toast");
        if (toast) {
          toast.textContent = item.message || (item.side + " " + item.symbol + " — " + item.badge);
          show(toast, true);
        }
      }
      if (item.dedup_key) {
        seenAlertKeys.add(item.dedup_key);
      }
    }
  } catch (error) {
    clear(byId("market-signal-feed"));
    const empty = byId("market-signals-empty");
    show(empty, true);
    empty.textContent = error.message;
  }
}

async function clearMarketSignals() {
  const button = byId("market-signals-clear");
  if (!button) {
    console.warn("Clear button not found in DOM");
    return;
  }
  button.disabled = true;
  button.textContent = "Clearing…";
  try {
    const params = new URLSearchParams();
    if (marketSignalState.source) params.set("source", marketSignalState.source);
    if (marketSignalState.symbol) params.set("symbol", marketSignalState.symbol);
    if (marketSignalState.side) params.set("side", marketSignalState.side);
    const url = "/api/ui-alerts/market-signals?" + params.toString();
    console.debug("Clearing market signals:", url);
    await api(url, { method: "DELETE" });
    await refreshMarketSignals();
  } catch (error) {
    console.error("Clear market signals failed:", error);
    button.textContent = "Clear market signals";
    const empty = byId("market-signals-empty");
    if (empty) {
      empty.textContent = error.message;
      show(empty, true);
    }
  } finally {
    button.disabled = false;
    button.textContent = "Clear market signals";
  }
}

function bindMarketSignalControls() {
  const source = byId("market-signal-source");
  if (source) {
    source.addEventListener("change", function (event) {
      marketSignalState.source = event.target.value;
      marketSignalPage = 1;
      refreshMarketSignals();
    });
  }
  const symbol = byId("market-signal-symbol");
  if (symbol) {
    symbol.addEventListener("change", function (event) {
      marketSignalState.symbol = event.target.value;
      marketSignalPage = 1;
      refreshMarketSignals();
    });
  }
  const side = byId("market-signal-side");
  if (side) {
    side.addEventListener("change", function (event) {
      marketSignalState.side = event.target.value;
      marketSignalPage = 1;
      refreshMarketSignals();
    });
  }
  const clearBtn = byId("market-signals-clear");
  if (clearBtn) {
    clearBtn.addEventListener("click", clearMarketSignals);
  } else {
    console.warn("market-signals-clear button not found during bind");
  }
}

let newsRegion = "india";
let newsQuery = "";
let newsCache = [];

function cachedNews(region) {
  try {
    const raw = JSON.parse(localStorage.getItem(cacheKey(region)) || "[]");
    const retention = normalizeRetention(localStorage.getItem(retentionKey()));
    const kept = pruneCache(Array.isArray(raw) ? raw : [], retention);
    localStorage.setItem(cacheKey(region), JSON.stringify(kept));
    return kept;
  } catch (error) {
    return [];
  }
}

function rememberNews(region, rows) {
  const stamped = rows.map(function (item) {
    return Object.assign({}, item, { cached_at: new Date().toISOString() });
  });
  const merged = mergeCache(cachedNews(region), stamped).slice(0, 100);
  try {
    localStorage.setItem(cacheKey(region), JSON.stringify(merged));
  } catch (error) {
    /* a full or disabled localStorage must not break the dashboard */
  }
  return merged;
}

function renderNews(items) {
  const feed = byId("news-feed");
  clear(feed);
  const shown = filterNews(items, newsQuery, newsRegion);
  const status = byId("news-cache-dashboard-status");
  const total = newsQuery ? shown.length : Math.max(newsTotal, shown.length);
  if (status) {
    status.textContent =
      shown.length + " of " + total + " headlines" +
      (newsQuery ? ' matching "' + newsQuery + '"' : "") +
      " · cached in this browser only";
  }
  if (!shown.length) {
    feed.appendChild(make(
      "li",
      "muted",
      newsQuery
        ? 'No cached headlines match "' + newsQuery + '" for ' + newsRegion + "."
        : "No matching headlines yet for " + newsRegion + "."
    ));
  }
  const pageCount = newsTotalPages(total, 10);
  newsPage = clampNewsPage(newsPage, pageCount);
  newsPageWindow(shown, newsPage, 10).forEach(function (item) {
    const row = make("li", "news-item");
    const headline = make("a", "news-headline", item.title);
    headline.href = item.link || "#";
    headline.target = "_blank";
    headline.rel = "noopener noreferrer";
    row.appendChild(headline);
    const meta = make("div", "news-meta");
    meta.appendChild(make("span", "news-time", formatTimestamp(item.published_at)));
    const tag = (item.matched_tickers || []).concat(item.matched_keywords || []).join(", ");
    if (tag) {
      meta.appendChild(make("span", "news-tag", tag));
    }
    const sentiment = String(item.sentiment || "NEUTRAL").toLowerCase();
    meta.appendChild(make("span", "news-sentiment " + sentiment, sentiment));
    const trust = String(item.badge || "LOW").toLowerCase();
    const trustNode = make(
      "span",
      "news-trust " + trust,
      "Authenticity: " + (item.badge || "LOW") + " " + (item.score || 0) + "%"
    );
    trustNode.title =
      "Source-tier trust heuristic (publisher tier plus corroboration), not editorial fact-checking.";
    meta.appendChild(trustNode);
    meta.appendChild(make("span", "news-source", item.source || ""));
    row.appendChild(meta);
    feed.appendChild(row);
  });
  const newsPageLabel = byId("news-page");
  if (newsPageLabel) { newsPageLabel.textContent = "Page " + newsPage + " of " + pageCount; }
  const newsPrev = byId("news-prev");
  const newsNext = byId("news-next");
  if (newsPrev) { newsPrev.disabled = newsPage <= 1; }
  if (newsNext) { newsNext.disabled = newsPage >= pageCount; }
}

async function loadNewsPage(page) {
  // Next/Prev go back to the server for the requested 10-row window; the
  // browser cache is only a local read-through copy, never the page authority.
  newsPage = Math.max(1, Number(page) || 1);
  const params = new URLSearchParams();
  params.set("region", newsRegion);
  params.set("limit", "10");
  params.set("offset", String((newsPage - 1) * 10));
  const data = await api("/api/news?" + params.toString());
  newsTotal = Number(data.total || 0);
  newsCache = mergeCache(newsCache, data.items || []);
  rememberNews(newsRegion, data.items || []);
  renderNews(newsCache);
}

async function refreshNews() {
  // Draw the browser copy immediately, then refresh page 1 for both regions
  // so a search never depends on which tab was last open.
  renderNews(newsCache);
  try {
    const results = await Promise.all(
      ["india", "world"].map(async function (region) {
        const params = new URLSearchParams();
        params.set("region", region);
        params.set("limit", "10");
        params.set("offset", "0");
        return api("/api/news?" + params.toString());
      })
    );
    const current = newsRegion === "world" ? results[1] : results[0];
    newsTotal = Number((current && current.total) || 0);
    newsCache = mergeCache(
      results.reduce(function (all, page) { return all.concat(page.items || []); }, []),
      newsCache
    );
    ["india", "world"].forEach(function (region) {
      rememberNews(
        region,
        newsCache.filter(function (item) { return !item.region || item.region === region; })
      );
    });
    renderNews(newsCache);
  } catch (error) {
    /* offline: the cached headlines already on screen stay readable */
  }
}

async function refreshNewsNow() {
  const button = byId("news-refresh");
  if (!button) { return; }
  button.disabled = true;
  button.textContent = "Refreshing\u2026";
  try {
    const result = await api("/api/news/refresh");
    await refreshNews();
    const status = byId("news-cache-dashboard-status");
    if (status) {
      const added = result.stored
        ? "Added " + result.stored + " new " +
          (result.stored === 1 ? "headline" : "headlines") + ". "
        : "No new headlines. ";
      status.textContent = added + status.textContent;
      if (result.stored) {
        notify(added.trim(), "ok");
      }
    }
  } catch (error) {
    const status = byId("news-cache-dashboard-status");
    if (status) { status.textContent = "News refresh failed: " + error.message; }
  } finally {
    button.disabled = false;
    button.textContent = "Refresh news";
  }
}

/* Diagnostics panel — renders /api/alerts/diagnostics */
async function refreshDiagnostics() {
  try {
    const data = await api("/api/alerts/diagnostics");
    renderDiagnostics(data);
  } catch (error) {
    console.debug("Diagnostics refresh failed:", error);
  }
}

function renderDiagnostics(data) {
  // Bot running
  const botRunning = byId("diag-bot-running");
  if (botRunning) {
    botRunning.textContent = data.bot_running ? "Yes" : "No";
    botRunning.classList.toggle("is-ok", data.bot_running);
    botRunning.classList.toggle("is-error", !data.bot_running);
  }
  // Worker active
  const workerActive = byId("diag-worker-active");
  if (workerActive) {
    workerActive.textContent = data.source_worker_active ? "Yes" : "No";
    workerActive.classList.toggle("is-ok", data.source_worker_active);
    workerActive.classList.toggle("is-warning", !data.source_worker_active);
  }
  // Active sources
  const sourcesActive = byId("diag-sources-active");
  if (sourcesActive) {
    sourcesActive.textContent = (data.sources_active || []).join(", ") || "none";
  }
  // Runtime sources
  const runtimeSources = byId("diag-runtime-sources");
  if (runtimeSources) {
    runtimeSources.textContent = (data.runtime_alert_sources || []).join(", ") || "none";
  }
  // Data source map
  const dataSourceMap = byId("diag-data-source-map");
  if (dataSourceMap) {
    const map = data.data_source || {};
    dataSourceMap.textContent = Object.keys(map).length
      ? Object.entries(map).map(function (e) { return e[0] + " → " + e[1]; }).join(", ")
      : "—";
  }
  // Last poll
  const lastPoll = byId("diag-last-poll");
  if (lastPoll) {
    lastPoll.textContent = data.last_poll_ts
      ? new Date(data.last_poll_ts).toLocaleTimeString()
      : "—";
  }
  // Last candles
  const lastCandles = byId("diag-last-candles");
  if (lastCandles) {
    const candles = data.last_candle_ts || {};
    lastCandles.textContent = Object.keys(candles).length
      ? Object.entries(candles).map(function (e) { return e[0] + " @ " + new Date(e[1]).toLocaleTimeString(); }).join(", ")
      : "—";
  }
  // Notify sources
  const notifySources = byId("diag-notify-sources");
  if (notifySources) {
    notifySources.textContent = (data.notify_sources || []).join(", ") || "none";
  }
  // Prediction profiles
  const predictionProfiles = byId("diag-prediction-profiles");
  if (predictionProfiles) {
    predictionProfiles.textContent = (data.prediction_profiles || []).join(", ") || "none";
  }
  // Bot store
  const botStore = byId("diag-bot-store");
  if (botStore) {
    botStore.textContent = data.bot_store_available ? "Available" : "Unavailable";
    botStore.classList.toggle("is-ok", data.bot_store_available);
    botStore.classList.toggle("is-error", !data.bot_store_available);
  }
  // UI store
  const uiStore = byId("diag-ui-store");
  if (uiStore) {
    uiStore.textContent = data.ui_store_available ? "Available" : "Unavailable";
    uiStore.classList.toggle("is-ok", data.ui_store_available);
    uiStore.classList.toggle("is-error", !data.ui_store_available);
  }
  // Health ring + verdict
  renderDiagnosticsHealth(data);
  // Source freshness chips
  renderDiagnosticsFreshness(data);
  // Pipeline stages + delivery donut (D4)
  renderPipeline(data);
  // Health checklist (replaces the plain reasons list), shown in the
  // checklist card and behind the health strip arrow — one renderer, so the
  // two views can never disagree.
  const stripChecks = byId("diagnostics-health-checks");
  if (stripChecks) {
    renderDiagnosticsChecklist(stripChecks, data);
  }
  const reasonsList = byId("diagnostics-reasons-list");
  if (reasonsList) {
    renderDiagnosticsChecklist(reasonsList, data);
  }
}


function renderDiagnosticsHealth(data) {
  const items = healthChecklist(data);
  const summary = healthSummary(items);
  const verdict = byId("diagnostics-health-verdict");
  const detail = byId("diagnostics-health-detail");
  const checked = byId("diagnostics-health-checked");
  const pct = byId("diagnostics-ring-pct");
  const ring = byId("diagnostics-ring-value");
  if (verdict) {
    verdict.textContent =
      summary.pct === 100
        ? "All " + summary.total + " checks passing"
        : summary.passed + " of " + summary.total + " checks passing";
    verdict.classList.toggle("is-ok", summary.level === "ok");
    verdict.classList.toggle("is-warning", summary.level === "warn");
    verdict.classList.toggle("is-error", summary.level === "error");
  }
  if (detail) {
    detail.textContent = data.bot_running
      ? "The bot is running and watching its sources."
      : "The bot process is not running; expand the checks to see why.";
  }
  if (checked) {
    checked.textContent = data.checked_at ? "Checked at " + data.checked_at : "";
  }
  if (pct) {
    pct.textContent = summary.pct + "%";
  }
  if (ring) {
    const radius = Number(ring.getAttribute("r")) || 26;
    const dash = ringDash(summary.pct, radius);
    ring.style.strokeDasharray = dash.circumference + " " + dash.circumference;
    ring.style.strokeDashoffset = String(dash.dashoffset);
    ring.classList.toggle("is-ok", summary.level === "ok");
    ring.classList.toggle("is-warning", summary.level === "warn");
    ring.classList.toggle("is-error", summary.level === "error");
  }
}


function renderPipeline(data) {
  const stages = pipelineStages(data, Date.now());
  const summary = pipelineSummary(stages);
  const summaryEl = byId("diagnostics-pipeline-summary");
  if (summaryEl) {
    summaryEl.textContent = summary.text;
    summaryEl.className = "diagnostics-pipeline-summary is-" + summary.level;
  }
  const list = byId("diagnostics-pipeline-steps");
  if (list) {
    clear(list);
    stages.forEach(function (stage) {
      const li = make("li", "diagnostics-step is-" + stage.level);
      const dot = make("span", "diagnostics-step-dot");
      dot.setAttribute("aria-hidden", "true");
      li.appendChild(dot);
      li.appendChild(make("span", "diagnostics-step-name", stage.label));
      li.appendChild(make("span", "diagnostics-step-detail", stage.detail));
      list.appendChild(li);
    });
  }
  renderDelivery(data.notification_health);
}


function renderDelivery(health) {
  const summary = deliverySummary(health);
  const verdict = byId("diagnostics-delivery-verdict");
  const detail = byId("diagnostics-delivery-detail");
  const pct = byId("diagnostics-delivery-pct");
  const arc = byId("diagnostics-delivery-arc");
  const ring = byId("diagnostics-delivery-ring");
  if (verdict) {
    verdict.textContent = summary.verdict;
    verdict.className = "diagnostics-delivery-verdict is-" + summary.level;
  }
  if (detail) {
    detail.textContent = summary.detail || "";
  }
  if (pct) {
    pct.textContent = summary.pct === null ? "—" : summary.pct + "%";
  }
  if (arc) {
    const radius = Number(arc.getAttribute("r")) || 26;
    const dash = ringDash(summary.pct === null ? 0 : summary.pct, radius);
    arc.style.strokeDasharray = dash.circumference + " " + dash.circumference;
    arc.style.strokeDashoffset = String(dash.dashoffset);
    arc.classList.toggle("is-ok", summary.level === "ok");
    arc.classList.toggle("is-warning", summary.level === "warning" || summary.level === "idle");
    arc.classList.toggle("is-error", summary.level === "error");
    arc.classList.toggle("is-unknown", summary.level === "unknown");
  }
  if (ring) {
    ring.setAttribute("aria-label", "Delivery: " + summary.verdict);
  }
}


function renderDiagnosticsFreshness(data) {
  const grid = byId("diagnostics-freshness-grid");
  if (!grid) {
    return;
  }
  clear(grid);
  const rows = sourceFreshness(data.last_candle_ts, Date.now());
  if (!rows.length) {
    grid.appendChild(
      make("p", "muted small diagnostics-freshness-empty", "No source has produced a candle yet."),
    );
    return;
  }
  rows.forEach(function (row) {
    const chip = make("div", "diagnostics-freshness-chip is-" + row.level);
    chip.title = row.lastTs ? "Last candle: " + row.lastTs : "";
    chip.appendChild(make("span", "diagnostics-freshness-source", row.source));
    chip.appendChild(make("span", "diagnostics-freshness-age", row.text));
    grid.appendChild(chip);
  });
}


function renderDiagnosticsChecklist(listEl, data) {
  clear(listEl);
  healthChecklist(data).forEach(function (item) {
    const li = make("li", "diagnostics-check " + (item.ok ? "is-ok" : "is-error"));
    const mark = make("span", "diagnostics-check-mark", item.ok ? "✓" : "!");
    mark.setAttribute("aria-hidden", "true");
    li.appendChild(mark);
    li.appendChild(make("span", "diagnostics-check-label", item.label));
    if (!item.ok && item.hint) {
      li.appendChild(make("span", "diagnostics-check-hint", item.hint));
    }
    listEl.appendChild(li);
  });
}


/* Dashboard hero — renders /api/dashboard/hero */
async function refreshDashboardHero() {
  try {
    const data = await api("/api/dashboard/hero");
    renderDashboardHero(data);
  } catch (error) {
    console.debug("Dashboard hero refresh failed:", error);
  }
}

function renderDashboardHero(data) {
  // Alert tokens are no longer rendered here: the top tile shows the bot's
  // delivered alerts; labelled crypto signals live in the Market Signals area.

  // Sector radar
  const sectorItems = byId("sector-items");
  if (sectorItems) {
    clear(sectorItems);
    (data.sectors || []).slice(0, 3).forEach(function (sector) {
      const el = document.createElement("div");
      el.className = "sector-item";
      const nameSpan = document.createElement("span");
      nameSpan.className = "sector-name";
      nameSpan.textContent = sector.name || "";
      el.appendChild(nameSpan);
      const scoreSpan = document.createElement("span");
      scoreSpan.className = "sector-score";
      scoreSpan.textContent = sector.score || 0;
      el.appendChild(scoreSpan);
      sectorItems.appendChild(el);
    });
  }

  // Watchlist picks
  const picksItems = byId("picks-items");
  if (picksItems) {
    clear(picksItems);
    (data.picks || []).slice(0, 3).forEach(function (pick) {
      const el = document.createElement("div");
      el.className = "pick-item";
      const symSpan = document.createElement("span");
      symSpan.className = "pick-symbol";
      symSpan.textContent = pick.symbol || "";
      el.appendChild(symSpan);
      const scoreSpan = document.createElement("span");
      scoreSpan.className = "pick-score";
      scoreSpan.textContent = pick.score || 0;
      el.appendChild(scoreSpan);
      picksItems.appendChild(el);
    });
  }

  // EOD projection
  const projectionItems = byId("projection-items");
  if (projectionItems) {
    clear(projectionItems);
    (data.projections || []).slice(0, 3).forEach(function (proj) {
      const el = document.createElement("div");
      el.className = "projection-item";
      const symSpan = document.createElement("span");
      symSpan.className = "projection-symbol";
      symSpan.textContent = proj.symbol || "";
      el.appendChild(symSpan);
      const valSpan = document.createElement("span");
      valSpan.className = "projection-value";
      valSpan.textContent = proj.range || "";
      el.appendChild(valSpan);
      projectionItems.appendChild(el);
    });
  }

  // Chart grid
  const chartGrid = byId("chart-grid");
  if (chartGrid) {
    clear(chartGrid);
    (data.chartGrid || []).forEach(function (chart) {
      const el = document.createElement("div");
      el.className = "chart-card";
      const symSpan = document.createElement("span");
      symSpan.className = "chart-symbol";
      symSpan.textContent = chart.symbol || "";
      el.appendChild(symSpan);
      const srcSpan = document.createElement("span");
      srcSpan.className = "chart-source";
      srcSpan.textContent = chart.source || "";
      el.appendChild(srcSpan);
      const priceSpan = document.createElement("span");
      priceSpan.className = "chart-price";
      priceSpan.textContent = Number(chart.price || 0).toFixed(2);
      el.appendChild(priceSpan);
      const removeBtn = document.createElement("button");
      removeBtn.className = "chart-remove";
      removeBtn.type = "button";
      removeBtn.textContent = "×";
      removeBtn.onclick = function () {
        el.remove();
      };
      el.appendChild(removeBtn);
      chartGrid.appendChild(el);
    });
  }
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.textContent;
}

function bindNewsTabs() {
  ["india", "world"].forEach(function (region) {
    const button = byId("news-" + region);
    if (!button) {
      return;
    }
    button.addEventListener("click", function () {
      newsRegion = region;
      ["india", "world"].forEach(function (other) {
        byId("news-" + other).setAttribute("aria-selected", other === region ? "true" : "false");
      });
      newsPage = 1;
      renderNews(newsCache);
      refreshNews();
    });
  });

  const search = byId("news-search");
  if (search) {
    search.addEventListener("input", function () {
      newsQuery = search.value;
      newsPage = 1;
      renderNews(newsCache);
    });
  }
  const presets = byId("news-search-presets");
  if (presets) {
    SEARCH_PRESETS.forEach(function (preset) {
      const button = make("button", "news-preset", preset.label);
      button.type = "button";
      button.addEventListener("click", function () {
        newsQuery = preset.term;
        if (search) {
          search.value = preset.term;
        }
        renderNews(newsCache);
      });
      presets.appendChild(button);
    });
  }
}

function bindChartGrid() {
  const btn = byId("chart-add-btn");
  if (!btn) {
    return;
  }
  btn.addEventListener("click", function () {
    openChartAddDialog();
  });
}

/**
 * The three Diagnostics disclosures: health checks, pipeline stages and the
 * checklist card. All start collapsed on every load (no persistence) and only
 * flip `hidden`/`aria-expanded` locally — no request, no storage, no mutation.
 */
function bindDiagnosticsToggles() {
  bindDisclosure("diagnostics-health-toggle", "diagnostics-health-checks");
  bindDisclosure("diagnostics-pipeline-toggle", "diagnostics-pipeline-steps");
  bindDisclosure("diagnostics-checklist-toggle", "diagnostics-reasons-list");
  bindDisclosure("diagnostics-data-toggle", "diagnostics-data-body");
}

function bindDisclosure(toggleId, panelId) {
  const toggle = byId(toggleId);
  const panel = byId(panelId);
  if (!toggle || !panel) {
    return;
  }
  toggle.addEventListener("click", function () {
    const expanded = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", expanded ? "false" : "true");
    panel.hidden = expanded;
    const text = toggle.querySelector(".diagnostics-toggle-text");
    if (text) {
      text.textContent = expanded
        ? toggle.dataset.labelShow || "Show"
        : toggle.dataset.labelHide || "Hide";
    }
  });
}

function openQADialog(source, symbol, qty) {
  const dialog = document.createElement("div");
  dialog.className = "chart-add-dialog";
  const overlay = document.createElement("div");
  overlay.className = "dialog-overlay";
  const panel = document.createElement("div");
  panel.className = "dialog-panel";

  const h3 = document.createElement("h3");
  h3.textContent = "Prediction Settings";
  panel.appendChild(h3);

  const p = document.createElement("p");
  p.className = "muted small";
  p.textContent = "Configure prediction preferences for " + symbol + " (" + source + ")";
  panel.appendChild(p);

  const form = document.createElement("div");
  form.className = "dialog-form";

  // Question 1: Primary Goal
  const goalLabel = document.createElement("label");
  goalLabel.textContent = "What's your primary goal?";
  const goalSelect = document.createElement("select");
  goalSelect.className = "dialog-select";
  [
    { value: "scalp", label: "Scalp trade (seconds–minutes)" },
    { value: "swing", label: "Swing hold (hours–days)" },
    { value: "invest", label: "Long-term invest (weeks–months)" },
    { value: "monitor", label: "Monitoring only" },
  ].forEach(function (o) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    goalSelect.appendChild(opt);
  });
  form.appendChild(goalLabel);
  form.appendChild(goalSelect);

  // Question 2: Risk Tolerance
  const riskLabel = document.createElement("label");
  riskLabel.textContent = "Risk tolerance?";
  const riskSelect = document.createElement("select");
  riskSelect.className = "dialog-select";
  [
    { value: "conservative", label: "Conservative" },
    { value: "moderate", label: "Moderate" },
    { value: "aggressive", label: "Aggressive" },
  ].forEach(function (o) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    riskSelect.appendChild(opt);
  });
  form.appendChild(riskLabel);
  form.appendChild(riskSelect);

  // Question 3: Timeframe
  const tfLabel = document.createElement("label");
  tfLabel.textContent = "Timeframe?";
  const tfSelect = document.createElement("select");
  tfSelect.className = "dialog-select";
  [
    { value: "intraday", label: "Intraday" },
    { value: "daily", label: "Daily" },
    { value: "weekly", label: "Weekly" },
  ].forEach(function (o) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    tfSelect.appendChild(opt);
  });
  form.appendChild(tfLabel);
  form.appendChild(tfSelect);

  // Buttons
  const btnBar = document.createElement("div");
  btnBar.className = "dialog-buttons";
  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "button";
  confirmBtn.textContent = "Apply & Add Chart";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "button button-quiet";
  cancelBtn.textContent = "Cancel";
  btnBar.appendChild(confirmBtn);
  btnBar.appendChild(cancelBtn);
  form.appendChild(btnBar);

  panel.appendChild(h3);
  panel.appendChild(p);
  panel.appendChild(form);
  overlay.appendChild(panel);
  dialog.appendChild(overlay);
  document.body.appendChild(dialog);

  confirmBtn.onclick = function () {
    const preferences = {
      goal: goalSelect.value,
      risk: riskSelect.value,
      timeframe: tfSelect.value,
    };
    // Store preferences for this symbol+source
    const key = "qa_prefs_" + source + "_" + symbol;
    localStorage.setItem(key, JSON.stringify(preferences));
    // Emit event for chart grid to pick up
    const ev = new CustomEvent("chart-add", {
      detail: { source: source, symbol: symbol, qty: qty, preferences: preferences },
      bubbles: true,
    });
    document.dispatchEvent(ev);
    document.body.removeChild(dialog);
  };

  cancelBtn.onclick = function () {
    document.body.removeChild(dialog);
  };

  overlay.onclick = function (e) {
    if (e.target === overlay) {
      document.body.removeChild(dialog);
    }
  };
}

function openChartAddDialog() {
  const dialog = document.createElement("div");
  dialog.className = "chart-add-dialog";
  // Will be built with DOM methods below
  const overlay = document.createElement("div");
  overlay.className = "dialog-overlay";
  const panel = document.createElement("div");
  panel.className = "dialog-panel";

  const h3 = document.createElement("h3");
  h3.textContent = "Add Chart";
  panel.appendChild(h3);

  const form = document.createElement("div");
  form.className = "dialog-form";

  // Source select
  const sourceLabel = document.createElement("label");
  sourceLabel.textContent = "Source";
  const sourceSelect = document.createElement("select");
  sourceSelect.className = "dialog-select";
  ["delayed", "crypto_showcase", "forex"].forEach(function (s) {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = s.replace(/_/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); });
    sourceSelect.appendChild(opt);
  });
  form.appendChild(sourceLabel);
  form.appendChild(sourceSelect);

  // Symbol input
  const symLabel = document.createElement("label");
  symLabel.textContent = "Symbol";
  const symInput = document.createElement("input");
  symInput.type = "text";
  symInput.className = "dialog-input";
  symInput.placeholder = "e.g. RELIANCE";
  form.appendChild(symLabel);
  form.appendChild(symInput);

  // Quantity input
  const qtyLabel = document.createElement("label");
  qtyLabel.textContent = "Quantity";
  const qtyInput = document.createElement("input");
  qtyInput.type = "number";
  qtyInput.className = "dialog-input";
  qtyInput.value = 1;
  qtyInput.min = 1;
  qtyInput.max = 10;
  form.appendChild(qtyLabel);
  form.appendChild(qtyInput);

  // Buttons
  const btnBar = document.createElement("div");
  btnBar.className = "dialog-buttons";
  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "button";
  addBtn.textContent = "Add Chart";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "button button-quiet";
  cancelBtn.textContent = "Cancel";
  btnBar.appendChild(addBtn);
  btnBar.appendChild(cancelBtn);
  form.appendChild(btnBar);

  panel.appendChild(h3);
  panel.appendChild(form);
  overlay.appendChild(panel);
  dialog.appendChild(overlay);
  document.body.appendChild(dialog);

  addBtn.onclick = function () {
    const source = sourceSelect.value;
    const symbol = symInput.value.trim();
    const qty = parseInt(qtyInput.value, 10) || 1;
    if (!symbol) {
      return;
    }
    // Close the first dialog and open the Q&A flow
    document.body.removeChild(dialog);
    openQADialog(source, symbol, qty);
  };

  cancelBtn.onclick = function () {
    document.body.removeChild(dialog);
  };

  overlay.onclick = function (e) {
    if (e.target === overlay) {
      document.body.removeChild(dialog);
    }
  };
}

/* ------------------------------------------------------------------ history */

function sideCell(side) {
  const cell = document.createElement("td");
  cell.appendChild(make("span", "badge " + (side === "BUY" ? "buy" : "sell"), side));
  return cell;
}

function populateSymbols(symbols) {
  const select = byId("history-symbol");
  const existing = Array.prototype.map.call(select.options, function (option) {
    return option.value;
  }).slice(1);
  const same = existing.length === symbols.length && existing.every(function (value, index) {
    return value === symbols[index];
  });
  if (same) {
    return;
  }
  const selected = select.value;
  clear(select);
  const all = document.createElement("option");
  all.value = "";
  all.textContent = "All symbols";
  select.appendChild(all);
  symbols.forEach(function (symbol) {
    const option = document.createElement("option");
    option.value = symbol;
    option.textContent = symbol;
    select.appendChild(option);
  });
  select.value = symbols.indexOf(selected) >= 0 ? selected : "";
  historyState.symbol = select.value;
}

function renderHistory(data) {
  historyState.page = data.page || 1;
  historyState.pages = data.pages || 1;
  const body = byId("history-body");
  clear(body);
  const items = data.items || [];
  items.forEach(function (item) {
    const row = document.createElement("tr");
    row.appendChild(make("td", "nowrap", formatTimestamp(item.ts)));
    row.appendChild(make("td", null, item.symbol));
    row.appendChild(sideCell(item.side));
    row.appendChild(make("td", "nowrap", "@ " + Number(item.price).toFixed(2)));
    row.appendChild(make("td", "reason-cell", reasonText(item)));
    const sourceCell = make("td", "nowrap");
    if (item.badge) {
      const badge = make("span", "source-badge", item.badge);
      badge.dataset.badge = item.badge;
      badge.title = item.market || item.source || "";
      sourceCell.appendChild(badge);
    } else {
      sourceCell.textContent = "—";
    }
    row.appendChild(sourceCell);
    body.appendChild(row);
  });
  const empty = byId("history-empty");
  show(empty, items.length === 0);
  if (!items.length) {
    empty.textContent = data.message || "No alert history yet. Bot alerts and labelled market signals appear here after they fire.";
  }
  byId("history-page").textContent =
    "Page " + historyState.page + " of " + historyState.pages + " · " +
    (data.total || 0) + " " + (data.total === 1 ? "alert" : "alerts");
  byId("history-prev").disabled = historyState.page <= 1;
  byId("history-next").disabled = historyState.page >= historyState.pages;
  populateSymbols(data.symbols || []);
}

async function loadHistory(page) {
  const params = new URLSearchParams();
  params.set("page", String(page));
  params.set("page_size", String(HISTORY_PAGE_SIZE));
  if (historyState.symbol) {
    params.set("symbol", historyState.symbol);
  }
  if (historyState.side) {
    params.set("side", historyState.side);
  }
  if (historyState.source) {
    params.set("source", historyState.source);
  }
  try {
    renderHistory(await api("/api/alerts/history?" + params.toString()));
  } catch (error) {
    clear(byId("history-body"));
    const empty = byId("history-empty");
    show(empty, true);
    empty.textContent = error.message;
    byId("history-page").textContent = "";
    byId("history-prev").disabled = true;
    byId("history-next").disabled = true;
  }
}

function bindHistoryControls() {
  byId("history-symbol").addEventListener("change", function (event) {
    historyState.symbol = event.target.value;
    loadHistory(1);
  });
  byId("history-side").addEventListener("change", function (event) {
    historyState.side = event.target.value;
    loadHistory(1);
  });
  if (byId("history-source")) {
    byId("history-source").addEventListener("change", function (event) {
      historyState.source = event.target.value;
      loadHistory(1);
    });
  }
  byId("history-refresh").addEventListener("click", function () {
    loadHistory(historyState.page);
  });
  byId("history-prev").addEventListener("click", function () {
    if (historyState.page > 1) {
      loadHistory(historyState.page - 1);
    }
  });
  byId("history-next").addEventListener("click", function () {
    if (historyState.page < historyState.pages) {
      loadHistory(historyState.page + 1);
    }
  });
}

/* --------------------------------------------------------------------- help */

async function loadAbout(force) {
  if (aboutLoaded && !force) {
    return;
  }
  try {
    const data = await api("/api/about");
    aboutLoaded = true;
    applyHostedMode(data);
    notifySources = data.notify_sources || [];
    byId("about-version").textContent = data.version;
    byId("about-mode").textContent = data.mode;
    byId("about-alerts-only").textContent = data.alerts_only_statement;
    const checklist = byId("about-checklist");
    clear(checklist);
    (data.checklist || []).forEach(function (text) {
      checklist.appendChild(make("li", null, text));
    });
    const warning = byId("about-settings-warning");
    if (data.settings_error) {
      warning.textContent = "Your settings need attention: " + data.settings_error;
      show(warning, true);
    } else {
      show(warning, false);
    }
    const sourcesNote = byId("alert-sources-note");
    if (sourcesNote) {
      const active = data.alert_sources || [];
      const notify = data.notify_sources || [];
      sourcesNote.textContent = active.length
        ? "Active chart alerts: " + active.join(", ") + ". In-app notifications: " +
          (notify.length ? notify.join(", ") : "none") +
          ". Set KITE_ALERTS_ALERT_SOURCES / KITE_ALERTS_NOTIFY_SOURCES in .env to change."
        : "Chart alerts are off. Set KITE_ALERTS_ALERT_SOURCES=nse_delayed,crypto_showcase " +
          "in .env and restart the dashboard to enable labelled alerts.";
      show(sourcesNote, true);
    }
    setChip(data.kite_configured, data.token_present);
    const upstoxChip = byId("upstox-chip");
    const upstoxLabel = byId("upstox-chip-text");
    if (upstoxChip && upstoxLabel) {
      const upstoxOn = Boolean(data.upstox_available);
      upstoxChip.dataset.state = upstoxOn ? "on" : "off";
      upstoxLabel.textContent = upstoxOn ? "Upstox: connected" : "Upstox: not connected";
    }
  } catch (error) {
    byId("about-version").textContent = "Could not load";
  }
}

/* --------------------------------------------------------------------- init */

async function loadInsights() {
  try {
    const data = await api("/api/alerts/insights");
    renderInsights(data);
  } catch (error) {
    console.debug("Failed to load alert insights:", error);
    const empty = byId("insights-empty");
    show(empty, true);
    empty.textContent = "Could not load insights: " + error.message;
  }
}

function renderInsights(data) {
  const body = byId("insights-body");
  const empty = byId("insights-empty");

  if (!data.available) {
    show(empty, true);
    empty.textContent = "Alert insights unavailable.";
    return;
  }

  const totalGraded = data.total_graded || 0;
  const winRate = data.overall_win_rate_pct || 0;

  const winRateEl = byId("insight-win-rate");
  const gradedEl = byId("insight-graded");
  if (winRateEl) winRateEl.textContent = winRate + "%";
  if (gradedEl) gradedEl.textContent = String(totalGraded);

  clear(body);
  const insights = data.symbol_insights || [];
  if (insights.length === 0) {
    show(empty, true);
    empty.textContent = "No graded alerts yet. Insights appear after EOD grading runs.";
    return;
  }

  show(empty, false);
  insights.forEach(function (item) {
    const row = document.createElement("tr");
    row.appendChild(make("td", null, item.symbol));
    row.appendChild(make("td", "nowrap", String(item.total_alerts)));
    row.appendChild(make("td", "nowrap", String(item.wins)));
    row.appendChild(make("td", "nowrap", String(item.losses)));
    const winRateCell = make("td", "nowrap");
    winRateCell.textContent = item.win_rate_pct + "%";
    winRateCell.style.color = item.win_rate_pct >= 50 ? "var(--buy)" : "var(--sell)";
    row.appendChild(winRateCell);
    row.appendChild(make("td", "nowrap", String(item.avg_eod_atr_multiple)));
    row.appendChild(make("td", "nowrap", item.avg_projected_move.toFixed(2)));
    row.appendChild(make("td", "nowrap", item.avg_actual_move.toFixed(2)));
    body.appendChild(row);
  });
}

/* --------------------------------------------------------------------- init */

function init() {
  newsCache = cachedNews(newsRegion);
  startConnectionChipRotation();
  bindHistoryControls();
  bindNewsTabs();
  bindChartGrid();
  bindDiagnosticsToggles();
  bindMarketSignalControls();
  document.addEventListener("chart-add", function (ev) {
    const d = ev.detail;
    const chartGrid = byId("chart-grid");
    if (!chartGrid) {
      return;
    }
    const el = document.createElement("div");
    el.className = "chart-card";
    const symSpan = document.createElement("span");
    symSpan.className = "chart-symbol";
    symSpan.textContent = d.symbol || "";
    el.appendChild(symSpan);
    const srcSpan = document.createElement("span");
    srcSpan.className = "chart-source";
    srcSpan.textContent = d.source || "";
    el.appendChild(srcSpan);
    const priceSpan = document.createElement("span");
    priceSpan.className = "chart-price";
    priceSpan.textContent = "--.--";
    el.appendChild(priceSpan);
    // Show preferences if available
    if (d.preferences) {
      const prefsSpan = document.createElement("span");
      prefsSpan.className = "chart-prefs";
      prefsSpan.title = "Goal: " + d.preferences.goal + ", Risk: " + d.preferences.risk + ", TF: " + d.preferences.timeframe;
      prefsSpan.textContent = "🎯 " + d.preferences.goal[0].toUpperCase() + d.preferences.goal.slice(1) + " / " + d.preferences.risk[0].toUpperCase() + d.preferences.risk.slice(1) + " / " + d.preferences.timeframe[0].toUpperCase() + d.preferences.timeframe.slice(1);
      el.appendChild(prefsSpan);
    }
    const removeBtn = document.createElement("button");
    removeBtn.className = "chart-remove";
    removeBtn.type = "button";
    removeBtn.textContent = "×";
    removeBtn.onclick = function () {
      el.remove();
    };
    el.appendChild(removeBtn);
    chartGrid.appendChild(el);
  });
  const botPrev = byId("bot-alerts-prev");
  const botNext = byId("bot-alerts-next");
  if (botPrev) { botPrev.addEventListener("click", function () { if (botAlertsPage > 1) { loadBotAlerts(botAlertsPage - 1); } }); }
  if (botNext) { botNext.addEventListener("click", function () { if (botAlertsPage < botAlertsPages) { loadBotAlerts(botAlertsPage + 1); } }); }
  const newsNowBtn = byId("news-refresh");
  if (newsNowBtn) { newsNowBtn.addEventListener("click", refreshNewsNow); }
  const newsPrevBtn = byId("news-prev");
  const newsNextBtn = byId("news-next");
  if (newsPrevBtn) {
    newsPrevBtn.addEventListener("click", async function () {
      if (newsPage <= 1) { return; }
      try { await loadNewsPage(newsPage - 1); } catch (error) { /* keep the current page */ }
    });
  }
  if (newsNextBtn) {
    newsNextBtn.addEventListener("click", async function () {
      if (newsPage >= newsTotalPages(newsTotal, 10)) { return; }
      try { await loadNewsPage(newsPage + 1); } catch (error) { /* keep the current page */ }
    });
  }
  const msPrev = byId("market-signals-prev");
  const msNext = byId("market-signals-next");
  if (msPrev) { msPrev.addEventListener("click", function () { if (marketSignalPage > 1) { marketSignalPage -= 1; refreshMarketSignals(); } }); }
  if (msNext) { msNext.addEventListener("click", function () { if (marketSignalPage < marketSignalPages) { marketSignalPage += 1; refreshMarketSignals(); } }); }
  byId("status-refresh").addEventListener("click", refreshStatus);
  window.addEventListener("hashchange", routeChange);
  loadAbout(false);
  showPage(currentRoute(), false);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}

/* Kite Alerts dashboard: sidebar, hash router and the read-only pages.
 *
 * Vanilla ES modules, no build step, no external requests. Every piece of text
 * from the API is written with textContent from ./dom.js.
 */

import { alertRow, api, byId, clear, formatTimestamp, make, reasonText, show } from "./dom.js";
import { initConnect, onShowConnect } from "./connect.js";
import { initPractice, onShowPractice } from "./practice.js";
import { initSettings, onShowSettings } from "./settings.js";
import { onShowChart } from "./chart.js";
import { HOSTED_BANNER_TEXT, isHosted, navRouteVisible } from "./hosted.js";
import {
  SEARCH_PRESETS,
  cacheKey,
  filterNews,
  mergeCache,
  normalizeRetention,
  pruneCache,
  retentionKey,
} from "./news_cache.js";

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
const HISTORY_PAGE_SIZE = 25;

let dashboardTimer = null;
let practiceStarted = false;
let settingsStarted = false;
let connectStarted = false;
let aboutLoaded = false;
let hostedMode = false;
let notifySources = [];
let seenAlertKeys = new Set();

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

function startDashboardTimer() {
  stopDashboardTimer();
  dashboardTimer = window.setInterval(function () {
    if (currentRoute() === "dashboard") {
      refreshStatus();
      refreshFeed();
      refreshNews();
    }
  }, 5000);
}

function stopDashboardTimer() {
  if (dashboardTimer !== null) {
    window.clearInterval(dashboardTimer);
    dashboardTimer = null;
  }
}

function showPage(route, focus) {
  document.querySelectorAll("[data-page]").forEach(function (section) {
    section.hidden = section.dataset.page !== route;
  });
  document.querySelectorAll(".side-nav a").forEach(function (link) {
    if (link.dataset.route === route) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
  byId("topbar-title").textContent = TITLES[route];
  document.title = "Kite Alerts — " + TITLES[route];
  window.scrollTo(0, 0);

  if (route === "dashboard") {
    refreshStatus();
    refreshFeed();
    refreshNews();
    startDashboardTimer();
  } else {
    stopDashboardTimer();
  }

  if (route === "chart") {
    onShowChart();
  }
  if (route === "alerts") {
    loadHistory(historyState.page);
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
  const card = byId("status-card");
  card.classList.toggle("is-running", running);
  card.classList.toggle("is-stopped", !running);
  byId("bot-status-label").textContent = label;
  byId("bot-status-detail").textContent = detail;
  byId("bot-status-checked").textContent = checked;
  byId("bot-status-dot").setAttribute("data-state", running ? "running" : "stopped");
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
        "Some alerts could not be delivered (" + failed + " failed, " + dead +
        " in the dead-letter log). Check your notification settings and the bot's logs.";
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

function renderFeed(data) {
  const feed = byId("alert-feed");
  clear(feed);
  const items = data.items || [];
  const empty = byId("feed-empty");
  show(empty, items.length === 0);
  if (!items.length) {
    empty.textContent = data.message || "No alerts yet. Try the Practice page.";
  }
  items.forEach(function (item) {
    feed.appendChild(alertRow(item));
  });
}

async function refreshFeed() {
  try {
    const data = await api("/api/ui-alerts/today?limit=20");
    renderFeed(data);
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
    // The status card already reports a connectivity problem.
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
  if (status) {
    status.textContent =
      shown.length + " of " + items.length + " cached headlines" +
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
  items = shown;
  items.forEach(function (item) {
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
}

async function refreshNews() {
  // Read-through cache: draw the browser copy immediately, then refresh both
  // regions so a search never depends on which tab was last open.
  renderNews(cachedNews(newsRegion));
  try {
    const results = await Promise.all(
      ["india", "world"].map(function (region) {
        return api("/api/news?region=" + encodeURIComponent(region) + "&limit=25");
      })
    );
    newsCache = mergeCache(
      results.reduce(function (all, page) { return all.concat(page.items || []); }, []),
      []
    );
    ["india", "world"].forEach(function (region) {
      rememberNews(
        region,
        newsCache.filter(function (item) { return !item.region || item.region === region; })
      );
    });
    renderNews(cachedNews(newsRegion));
  } catch (error) {
    /* offline: the cached headlines already on screen stay readable */
  }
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
      renderNews(cachedNews(newsRegion));
      refreshNews();
    });
  });

  const search = byId("news-search");
  if (search) {
    search.addEventListener("input", function () {
      newsQuery = search.value;
      renderNews(cachedNews(newsRegion));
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
        renderNews(cachedNews(newsRegion));
      });
      presets.appendChild(button);
    });
  }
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
    empty.textContent = data.message || "No alerts yet. Try the Practice page.";
  }
  byId("history-page").textContent =
    "Page " + historyState.page + " of " + historyState.pages + " · " +
    (data.total || 0) + " alert(s)";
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
  } catch (error) {
    byId("about-version").textContent = "Could not load";
  }
}

/* --------------------------------------------------------------------- init */

function init() {
  bindHistoryControls();
  bindNewsTabs();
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

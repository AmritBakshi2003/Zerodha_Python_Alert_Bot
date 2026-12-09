/* Chart page "new zone" (CH1).
 *
 * Read-only panels under the existing chart: Live vs projected EOD, the sector
 * boom board, the Today-vs-expected-EOD grid and deterministic insights. All
 * text is written with textContent from ./dom.js; this module never sends an
 * alert and never contacts a market-data provider directly.
 */

import { api, byId, clear, make, show } from "./dom.js";
import { chartSelection } from "./chart.js";
import { notify } from "./toast.js";
import {
  PINS_KEY,
  conePoints,
  degradedText,
  formatPct,
  formatPriceValue,
  isPinned,
  orderCards,
  rangeText,
  remainingText,
  stateText,
  tierLabel,
  togglePin,
} from "./chart_zone_model.js";

const REFRESH_MS = 60000;
const HELP_URL = "/static/help/chart-zone.json";

const zone = {
  started: false,
  timer: null,
  help: {},
  pins: [],
  sector: "",
  selection: { source: "nse_delayed", symbol: "", interval: "5m" },
  coneChart: null,
  coneKey: "",
};

function cssVar(name, fallback) {
  try {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  } catch (error) {
    return fallback;
  }
}

function readPins() {
  try {
    const raw = window.localStorage.getItem(PINS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === "string") : [];
  } catch (error) {
    return [];
  }
}

function savePins(pins) {
  zone.pins = pins;
  try {
    window.localStorage.setItem(PINS_KEY, JSON.stringify(pins));
  } catch (error) {
    /* Private mode: pins stay in memory for this visit. */
  }
}

function selectionChanged() {
  const next = chartSelection();
  zone.selection = next;
  return next;
}

function requestedStillCurrent(requested) {
  const now = chartSelection();
  return (
    requested.source === now.source &&
    requested.symbol === now.symbol &&
    requested.interval === now.interval
  );
}

async function refreshZone() {
  if (document.visibilityState === "hidden") {
    return;
  }
  const selection = selectionChanged();
  if (!selection.symbol) {
    return;
  }
  await Promise.allSettled([
    refreshProjection(selection),
    refreshSectors(selection),
    refreshGrid(selection),
    refreshInsights(selection),
  ]);
}

/* ------------------------------------------------------------- projection */

async function refreshProjection(selection) {
  const params = new URLSearchParams({
    source: selection.source,
    symbol: selection.symbol,
    interval: String(selection.interval),
  });
  try {
    const payload = await api("/api/chart/projection?" + params.toString());
    if (requestedStillCurrent(selection)) {
      renderProjection(payload);
    }
  } catch (error) {
    showProjectionError(error);
  }
}

function metric(label, value, note) {
  const row = make("div", "zone-metric");
  row.appendChild(make("span", "zone-metric-label", label));
  row.appendChild(make("span", "zone-metric-value", value));
  if (note) {
    row.appendChild(make("span", "zone-metric-note", note));
  }
  return row;
}

function renderProjection(payload) {
  const badge = byId("projection-badge");
  if (badge) {
    const value = String(payload.badge || "DELAYED");
    badge.textContent = value;
    badge.setAttribute("data-badge", value);
  }
  byId("projection-tier").textContent = tierLabel(payload);
  const stateLine = [stateText(payload.state), payload.market ? payload.market.label : ""]
    .filter(Boolean)
    .join(" · ");
  byId("projection-state").textContent = stateLine;

  const ranges = payload.ranges;
  const live = byId("projection-live");
  if (ranges) {
    live.textContent =
      "Now " +
      formatPriceValue(payload.current) +
      " · 80% " +
      rangeText(ranges["80"]) +
      " · " +
      remainingText(ranges.remaining_minutes);
  } else if (payload.state === "unsupported") {
    live.textContent =
      "Now " + formatPriceValue(payload.current) + " · " + stateText(payload.state);
  } else {
    live.textContent =
      "Now " + formatPriceValue(payload.current) + " · no range drawn";
  }

  const metrics = byId("projection-metrics");
  clear(metrics);
  if (ranges) {
    metrics.appendChild(metric("50% range", rangeText(ranges["50"]), "half the outcomes"));
    metrics.appendChild(metric("80% range", rangeText(ranges["80"]), "volatility envelope"));
    metrics.appendChild(metric("Session left", remainingText(ranges.remaining_minutes)));
  }
  const age = Number(payload.data_age_seconds);
  metrics.appendChild(
    metric(
      "Data age",
      Number.isFinite(age) ? Math.round(age) + "s" : "—",
      payload.as_of ? "as of " + payload.as_of + " IST" : ""
    )
  );
  const guard = payload.guardrails;
  if (guard) {
    metrics.appendChild(
      metric("ADX(14)", guard.adx === null || guard.adx === undefined ? "—" : String(guard.adx))
    );
  }

  const calibration = payload.calibration;
  byId("projection-calibration").textContent = calibration
    ? "Self-check: " + String(calibration.text || "not enough history")
    : "Self-check: not enough history";
  const quality = payload.data_quality;
  const qualityText = quality && quality.text ? quality.text : "";
  const degraded = degradedText(payload);
  byId("projection-quality").textContent = [degraded, qualityText].filter(Boolean).join(" · ");

  renderWhy(payload.why || []);
  renderCone(payload);
}

function renderWhy(rows) {
  const box = byId("projection-why");
  clear(box);
  if (!rows.length) {
    return;
  }
  const details = make("details", "zone-why-box");
  details.appendChild(make("summary", "", "How this is computed"));
  const list = make("ul", "zone-why-list");
  rows.forEach((row) => {
    const item = make("li", "zone-why-row");
    const value = row.value === null || row.value === undefined ? "—" : String(row.value);
    const suffix = row.unit ? " " + row.unit : "";
    item.appendChild(
      make("span", "zone-why-label", row.label + ": " + value + suffix)
    );
    item.appendChild(
      make(
        "span",
        "zone-why-source",
        row.source + (row.placeholder ? " · placeholder input" : "")
      )
    );
    list.appendChild(item);
  });
  details.appendChild(list);
  box.appendChild(details);
}

function teardownCone() {
  if (zone.coneChart) {
    zone.coneChart.remove();
    zone.coneChart = null;
  }
  zone.coneKey = "";
}

function renderCone(payload) {
  const container = byId("projection-cone");
  if (!container) {
    return;
  }
  const points = conePoints(payload);
  const ranges = payload.ranges;
  if (!points) {
    teardownCone();
    container.textContent = "";
    container.setAttribute(
      "aria-label",
      payload.state === "unsupported" ? stateText(payload.state) : "No end-of-day range is drawn."
    );
    return;
  }
  const label =
    "Estimated end-of-day range. 80%: " +
    rangeText(ranges["80"]) +
    ". 50%: " +
    rangeText(ranges["50"]) +
    ". This is a volatility envelope, not a prediction.";
  container.setAttribute("aria-label", label);
  const key = [
    payload.symbol || "",
    payload.state || "",
    String(payload.as_of_epoch || ""),
    String(points.current),
  ].join("|");
  if (zone.coneChart && zone.coneKey === key) {
    return;
  }
  teardownCone();
  container.textContent = "";
  if (!window.LightweightCharts) {
    container.appendChild(make("p", "muted small", label));
    return;
  }
  const L = window.LightweightCharts;
  const accent = cssVar("--accent", "#14532d");
  const muted = cssVar("--muted", "#55616d");
  const panel = cssVar("--panel", "#ffffff");
  const border = cssVar("--border", "#d7dde3");
  const chart = L.createChart(container, {
    autoSize: true,
    layout: {
      background: { type: "solid", color: panel },
      textColor: muted,
      fontSize: 11,
    },
    grid: {
      vertLines: { visible: false },
      horzLines: { visible: false },
    },
    rightPriceScale: {
      borderVisible: false,
      scaleMargins: { top: 0.15, bottom: 0.15 },
    },
    timeScale: { visible: false, borderVisible: false },
    crosshair: { mode: L.CrosshairMode.Normal },
    handleScroll: false,
    handleScale: false,
  });
  zone.coneChart = chart;
  zone.coneKey = key;

  const currentLine = chart.addSeries(L.LineSeries, {
    color: border,
    lineWidth: 1,
    lineStyle: 2,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: false,
  });
  currentLine.setData([
    { time: points.start, value: points.current },
    { time: points.end, value: points.current },
  ]);
  points.bands.forEach((band) => {
    const wide = band.id === "80";
    const options = {
      color: wide ? muted : accent,
      lineWidth: wide ? 1 : 2,
      lineStyle: wide ? 2 : 0,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    };
    const upper = chart.addSeries(L.LineSeries, options);
    upper.setData(band.upper);
    const lower = chart.addSeries(L.LineSeries, options);
    lower.setData(band.lower);
  });
  chart.timeScale().fitContent();
}

function showProjectionError(error) {
  byId("projection-tier").textContent = "VOLATILITY RANGE (not a prediction)";
  byId("projection-state").textContent = "Projection unavailable.";
  byId("projection-live").textContent = error && error.message ? error.message : "Unavailable.";
  const metrics = byId("projection-metrics");
  clear(metrics);
  byId("projection-calibration").textContent = "";
  byId("projection-quality").textContent = "";
  const box = byId("projection-why");
  clear(box);
  teardownCone();
  const cone = byId("projection-cone");
  if (cone) {
    cone.textContent = "";
    cone.setAttribute("aria-label", "Projection unavailable.");
  }
}

/* ----------------------------------------------------------------- sectors */

async function refreshSectors(selection) {
  try {
    const payload = await api("/api/chart/sectors");
    if (requestedStillCurrent(selection)) {
      renderSectors(payload);
    }
  } catch (error) {
    renderSectorNote(
      error && error.message ? error.message : "Sector board unavailable."
    );
  }
}

function renderSectorNote(text) {
  byId("sector-note").textContent = text;
}

function renderSectors(payload) {
  const list = byId("sector-list");
  clear(list);
  const showcase = byId("sector-showcase");
  clear(showcase);
  if (!payload || payload.state === "unavailable") {
    renderSectorNote(degradedText(payload) || "Sector board unavailable.");
    return;
  }
  const rows = Array.isArray(payload.sectors) ? payload.sectors : [];
  rows.forEach((row) => list.appendChild(sectorRow(row)));
  const tiles = Array.isArray(payload.showcase) ? payload.showcase : [];
  tiles.forEach((tile) => showcase.appendChild(showcaseTile(tile)));
  const notes = [];
  if (payload.degraded_reason) {
    notes.push(payload.degraded_reason);
  }
  if (payload.benchmark) {
    notes.push("NIFTY 50 " + formatPct(payload.benchmark.change_pct));
  }
  notes.push("Constituents as of " + (payload.config_as_of || "unknown") + "; verify against NSE.");
  notes.push(
    "News tone weight " +
      Math.round(Number(payload.news_weight || 0) * 100) +
      "%, only with two sources."
  );
  renderSectorNote(notes.join(" · "));
}

function sectorRow(row) {
  const item = make("li", "sector-row");
  const button = make("button", "sector-main");
  button.type = "button";
  button.setAttribute("data-sector", String(row.id || ""));
  if (zone.sector && String(row.id) === zone.sector) {
    button.classList.add("is-selected");
  }
  button.appendChild(make("span", "sector-rank", row.rank ? "#" + row.rank : "—"));
  const name = make("span", "sector-name", String(row.name || row.id || ""));
  button.appendChild(name);
  if (row.badge) {
    button.appendChild(make("span", "sector-badge", String(row.badge)));
  }
  const change = make("span", "sector-change", formatPct(row.change_pct));
  change.setAttribute("data-side", Number(row.change_pct) >= 0 ? "BUY" : "SELL");
  button.appendChild(change);
  item.appendChild(button);
  const meta = make("p", "sector-meta");
  meta.textContent =
    "Breadth " +
    (row.breadth_pct === null || row.breadth_pct === undefined
      ? "—"
      : Math.round(Number(row.breadth_pct)) + "%") +
    " · RS " +
    formatPct(row.relative_strength_pct) +
    " · coverage " +
    String(row.coverage || 0) +
    "/" +
    String(row.total || 0);
  item.appendChild(meta);
  if (row.constituents === 0) {
    item.appendChild(make("p", "sector-meta muted", "No constituent data yet."));
  }
  const evidence = row.evidence || {};
  const top = Array.isArray(evidence.top_contributors) ? evidence.top_contributors : [];
  const headlines = Array.isArray(evidence.headlines) ? evidence.headlines : [];
  if (top.length || headlines.length) {
    const details = make("details", "sector-evidence");
    details.appendChild(make("summary", "", "Evidence"));
    const list = make("ul", "sector-evidence-list");
    top.forEach((entry) => {
      list.appendChild(
        make(
          "li",
          "",
          String(entry.symbol || "") + " " + formatPct(entry.change_pct)
        )
      );
    });
    headlines.forEach((entry) => {
      list.appendChild(
        make("li", "", String(entry.title || "") + " — " + String(entry.source || ""))
      );
    });
    details.appendChild(list);
    item.appendChild(details);
  }
  return item;
}

function showcaseTile(tile) {
  const card = make("div", "showcase-tile");
  card.appendChild(make("span", "showcase-label", String(tile.label || "")));
  const badge = make("span", "source-badge", String(tile.badge || ""));
  badge.setAttribute("data-badge", String(tile.badge || ""));
  card.appendChild(badge);
  card.appendChild(make("p", "showcase-symbol", String(tile.symbol_label || tile.symbol || "")));
  card.appendChild(make("p", "showcase-change", formatPct(tile.change_pct)));
  card.appendChild(make("p", "showcase-note", String(tile.notice || "Info only.")));
  return card;
}

/* -------------------------------------------------------------------- grid */

async function refreshGrid(selection) {
  const params = new URLSearchParams({
    source: selection.source,
    interval: String(selection.interval),
  });
  try {
    const payload = await api("/api/chart/grid-eod?" + params.toString());
    if (requestedStillCurrent(selection)) {
      renderGrid(payload);
    }
  } catch (error) {
    const box = byId("grid-cards");
    clear(box);
    box.appendChild(make("p", "muted", error && error.message ? error.message : "Grid unavailable."));
    byId("grid-note").textContent = "";
  }
}

function sparkline(values) {
  const numbers = (Array.isArray(values) ? values : [])
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 120 32");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Today's price path");
  svg.setAttribute("class", "grid-spark");
  if (numbers.length < 2) {
    return svg;
  }
  const low = Math.min.apply(null, numbers);
  const high = Math.max.apply(null, numbers);
  const span = high - low || 1;
  const points = numbers
    .map((value, index) => {
      const x = (index / (numbers.length - 1)) * 118 + 1;
      const y = 30 - ((value - low) / span) * 28;
      return x.toFixed(1) + "," + y.toFixed(1);
    })
    .join(" ");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("points", points);
  line.setAttribute("fill", "none");
  line.setAttribute("stroke", "currentColor");
  line.setAttribute("stroke-width", "1.5");
  line.setAttribute("vector-effect", "non-scaling-stroke");
  svg.appendChild(line);
  return svg;
}

function renderGrid(payload) {
  const box = byId("grid-cards");
  clear(box);
  const cards = orderCards(payload.cards || [], zone.pins);
  if (!cards.length) {
    box.appendChild(make("p", "muted", "Add a symbol to the watchlist to fill this grid."));
  }
  cards.forEach((card) => box.appendChild(gridCard(card)));
  const notes = [];
  if (payload.degraded_reason) {
    notes.push(payload.degraded_reason);
  }
  notes.push("Estimate, not advice. Pins are stored in this browser only.");
  byId("grid-note").textContent = notes.join(" · ");
}

function gridCard(card) {
  const article = make("article", "grid-card");
  article.setAttribute("data-state", String(card.state || "unavailable"));
  const head = make("div", "grid-card-head");
  const symbol = make("button", "grid-symbol", String(card.label || card.symbol || ""));
  symbol.type = "button";
  symbol.setAttribute("data-symbol", String(card.symbol || ""));
  head.appendChild(symbol);
  const pinned = isPinned(zone.pins, String(card.symbol || ""));
  const pin = make("button", "pin-button", pinned ? "Pinned" : "Pin");
  pin.type = "button";
  pin.setAttribute("data-pin", String(card.symbol || ""));
  pin.setAttribute("aria-pressed", pinned ? "true" : "false");
  head.appendChild(pin);
  article.appendChild(head);

  const change = make("p", "grid-change", formatPct(card.change_pct));
  change.setAttribute("data-side", Number(card.change_pct) >= 0 ? "BUY" : "SELL");
  article.appendChild(change);
  article.appendChild(sparkline(card.sparkline));

  if (card.ranges) {
    const ranges = make("p", "grid-range");
    ranges.textContent =
      "80% " +
      rangeText(card.ranges["80"]) +
      " · 50% " +
      rangeText(card.ranges["50"]);
    article.appendChild(ranges);
    article.appendChild(
      make("p", "grid-meta", remainingText(card.ranges.remaining_minutes))
    );
  } else {
    article.appendChild(make("p", "grid-range muted", stateText(card.state)));
  }
  if (card.delta_atr_multiple !== null && card.delta_atr_multiple !== undefined) {
    article.appendChild(
      make("p", "grid-meta", "Mid-range distance: " + String(card.delta_atr_multiple) + " ATR")
    );
  }
  if (card.degraded_reason) {
    article.appendChild(make("p", "grid-meta muted", String(card.degraded_reason)));
  }
  return article;
}

/* ---------------------------------------------------------------- insights */

async function refreshInsights(selection) {
  const params = new URLSearchParams({
    source: selection.source,
    symbol: selection.symbol,
  });
  if (zone.sector) {
    params.set("sector", zone.sector);
  }
  try {
    const payload = await api("/api/chart/insights?" + params.toString());
    if (requestedStillCurrent(selection)) {
      renderInsights(payload);
    }
  } catch (error) {
    const list = byId("insight-list");
    clear(list);
    byId("chart-insights-note").textContent =
      error && error.message ? error.message : "Insights unavailable.";
  }
}

function renderInsights(payload) {
  const list = byId("insight-list");
  clear(list);
  const insights = Array.isArray(payload.insights) ? payload.insights : [];
  insights.forEach((insight) => list.appendChild(insightRow(insight)));
  const note = byId("chart-insights-note");
  if (!insights.length) {
    note.textContent = degradedText(payload) || "No usable data yet, so no insight is shown.";
    return;
  }
  note.textContent = payload.note || "Deterministic templates. Not advice.";
}

function insightRow(insight) {
  const item = make("li", "insight-row");
  const link = make("a", "insight-text", String(insight.text || ""));
  link.href = String(insight.link || "#chart-zone");
  item.appendChild(link);
  const evidence = Array.isArray(insight.evidence) ? insight.evidence : [];
  if (evidence.length) {
    const details = make("details", "insight-evidence");
    details.appendChild(make("summary", "", "Evidence"));
    const list = make("ul", "insight-evidence-list");
    evidence.forEach((entry) => {
      const row = make("li", "");
      row.textContent =
        String(entry.what || "") +
        ": " +
        String(entry.value || "") +
        " (" +
        String(entry.source || "") +
        ", " +
        String(entry.age || "") +
        ")";
      list.appendChild(row);
    });
    details.appendChild(list);
    item.appendChild(details);
  }
  return item;
}

/* ------------------------------------------------------------- help / wiring */

async function loadHelp() {
  try {
    const data = await api(HELP_URL);
    zone.help = data && typeof data === "object" ? data : {};
  } catch (error) {
    zone.help = {};
  }
}

function bindHelp() {
  const root = byId("chart-zone");
  if (!root) {
    return;
  }
  root.addEventListener("click", function (event) {
    const button = event.target.closest(".help-toggle");
    if (!button) {
      return;
    }
    const panel = button.closest("[data-help-id]");
    if (!panel) {
      return;
    }
    const entry = zone.help[panel.getAttribute("data-help-id")];
    const text = panel.querySelector(".help-text");
    if (!entry || !text) {
      return;
    }
    text.textContent =
      String(entry.title || "") +
      ". " +
      String(entry.what || "") +
      " Data: " +
      String(entry.data_source || "") +
      " Status: " +
      String(entry.status || "") +
      " Where: " +
      String(entry.where_used || "");
    const open = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", open ? "false" : "true");
    show(text, !open);
  });
}

function bindZone() {
  const root = byId("chart-zone");
  if (!root) {
    return;
  }
  bindHelp();
  root.addEventListener("click", function (event) {
    const pin = event.target.closest("[data-pin]");
    if (pin) {
      const symbol = String(pin.getAttribute("data-pin") || "");
      if (symbol) {
        savePins(togglePin(zone.pins, symbol));
        const selection = chartSelection();
        refreshGrid(selection);
      }
      return;
    }
    const symbolButton = event.target.closest("[data-symbol]");
    if (symbolButton) {
      const symbol = String(symbolButton.getAttribute("data-symbol") || "");
      const select = byId("chart-symbol");
      if (symbol && select) {
        select.value = symbol;
        select.dispatchEvent(new Event("change"));
      }
      return;
    }
    const sectorButton = event.target.closest("[data-sector]");
    if (sectorButton) {
      const chosen = String(sectorButton.getAttribute("data-sector") || "");
      zone.sector = zone.sector === chosen ? "" : chosen;
      const selection = chartSelection();
      refreshSectors(selection);
      refreshInsights(selection);
    }
  });
  const add = byId("grid-add");
  if (add) {
    add.addEventListener("click", function () {
      const toggle = byId("chart-watchlist-toggle");
      if (toggle) {
        toggle.click();
      } else {
        notify("Open the chart to add a symbol.", "info");
      }
    });
  }
  window.addEventListener("chart:selection", function () {
    refreshZone();
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      refreshZone();
    }
  });
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  root.setAttribute("data-reduced-motion", reduced ? "true" : "false");
}

function startTimer() {
  if (zone.timer !== null) {
    return;
  }
  zone.timer = window.setInterval(function () {
    if (document.visibilityState === "visible") {
      refreshZone();
    }
  }, REFRESH_MS);
}

export async function onShowChartZone() {
  const root = byId("chart-zone");
  if (!root) {
    return;
  }
  if (!zone.started) {
    zone.started = true;
    zone.pins = readPins();
    bindZone();
    await loadHelp();
    startTimer();
  }
  await refreshZone();
}

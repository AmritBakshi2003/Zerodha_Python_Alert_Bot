/* Settings page: the form is generated from /api/settings metadata.
 *
 * Secret fields are write-only: the browser never receives their value, only
 * "set" / "not set". Saving sends every visible value plus only the secrets the
 * user actually typed; an empty secret input means "leave it alone".
 */

import { api, byId, clear, make, setStatus, show } from "./dom.js";
import { notify } from "./toast.js";
import { attachTooltips, tipForAction, tipForField } from "./tooltip.js";
import {
  RETENTION_PRESETS,
  cacheKey,
  normalizeRetention,
  retentionKey,
} from "./news_cache.js";

const state = {
  data: null,
  entries: new Map(),
  loaded: false,
  dirty: false,
};

function fieldId(key) {
  return "f-" + key;
}

function setDirty(value) {
  state.dirty = value;
  const banner = byId("unsaved-banner");
  if (banner) {
    banner.hidden = !value;
  }
}

function clearErrors() {
  state.entries.forEach(function (entry) {
    entry.container.classList.remove("has-error");
    entry.error.textContent = "";
  });
}

function showFieldError(key, message) {
  const entry = state.entries.get(key);
  if (!entry) {
    return false;
  }
  entry.container.classList.add("has-error");
  entry.error.textContent = message;
  return true;
}

function helpNode(field) {
  const help = make("p", "help", field.help);
  help.id = "h-" + field.key;
  return help;
}

function errorNode(field) {
  const error = make("p", "field-error");
  error.id = "e-" + field.key;
  error.setAttribute("aria-live", "polite");
  return error;
}

function labelled(field, control) {
  const label = make("label", null, field.label);
  label.htmlFor = control.id;
  return label;
}

function numberInput(field) {
  const input = document.createElement("input");
  input.type = "number";
  input.id = fieldId(field.key);
  input.step = field.type === "int" ? "1" : "any";
  if (field.min !== null && field.min !== undefined) {
    input.min = String(field.min);
  }
  if (field.max !== null && field.max !== undefined) {
    input.max = String(field.max);
  }
  input.value = field.value === null || field.value === undefined ? "" : String(field.value);
  return input;
}

function textInput(field) {
  const input = document.createElement("input");
  input.type = "text";
  input.id = fieldId(field.key);
  input.value = Array.isArray(field.value) ? field.value.join(", ") : (field.value || "");
  if (field.type === "list") {
    input.placeholder = "NSE:RELIANCE, NFO:NIFTY-FUT";
  }
  return input;
}

function secretField(field) {
  const wrap = make("div", "field");
  const input = document.createElement("input");
  input.type = "password";
  input.id = fieldId(field.key);
  input.autocomplete = "new-password";
  input.placeholder = "Leave blank to keep the saved value";
  const label = labelled(field, input);

  const row = make("div", "secret-row");
  row.appendChild(input);

  const pill = make("span", "pill");
  pill.id = "pill-" + field.key;
  pill.dataset.state = field.is_set ? "set" : "not-set";
  pill.textContent = field.is_set ? "Set" : "Not set";
  row.appendChild(pill);

  const clearButton = make("button", "button button-quiet", "Clear");
  clearButton.type = "button";
  clearButton.dataset.tip =
    "Removes the saved secret. Press Save settings to keep the change.";
  clearButton.addEventListener("click", function () {
    clearSecret(field.key, pill, clearButton);
  });
  row.appendChild(clearButton);

  wrap.appendChild(label);
  wrap.appendChild(row);
  wrap.appendChild(helpNode(field));
  const error = errorNode(field);
  wrap.appendChild(error);

  state.entries.set(field.key, {
    field: field,
    container: wrap,
    error: error,
    get: function () {
      return input.value ? input.value : null;
    },
    set: function (value) {
      input.value = value || "";
    },
  });
  input.addEventListener("input", function () {
    setDirty(true);
    wrap.classList.remove("has-error");
    error.textContent = "";
  });
  return wrap;
}

function boolField(field) {
  const wrap = make("div", "field checkbox");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.id = fieldId(field.key);
  input.checked = Boolean(field.value);
  const label = labelled(field, input);
  wrap.appendChild(input);
  wrap.appendChild(label);
  wrap.appendChild(helpNode(field));
  const error = errorNode(field);
  wrap.appendChild(error);

  state.entries.set(field.key, {
    field: field,
    container: wrap,
    error: error,
    get: function () {
      return input.checked;
    },
    set: function (value) {
      input.checked = Boolean(value);
    },
  });
  input.addEventListener("change", function () {
    setDirty(true);
  });
  return wrap;
}

function choiceField(field) {
  const wrap = make("div", "field");
  const select = document.createElement("select");
  select.id = fieldId(field.key);
  (field.choices || []).forEach(function (choice) {
    const option = document.createElement("option");
    option.value = choice;
    option.textContent = choice;
    select.appendChild(option);
  });
  select.value = field.value;
  const label = labelled(field, select);
  wrap.appendChild(label);
  wrap.appendChild(select);
  wrap.appendChild(helpNode(field));
  const error = errorNode(field);
  wrap.appendChild(error);

  state.entries.set(field.key, {
    field: field,
    container: wrap,
    error: error,
    get: function () {
      return select.value;
    },
    set: function (value) {
      select.value = value;
    },
  });
  select.addEventListener("change", function () {
    setDirty(true);
  });
  return wrap;
}

function multiField(field) {
  const wrap = document.createElement("fieldset");
  wrap.className = "field";
  wrap.id = fieldId(field.key);
  const legend = document.createElement("legend");
  legend.className = "field-label";
  legend.textContent = field.label;
  wrap.appendChild(legend);

  const row = make("div", "channel-row");
  const boxes = new Map();
  (field.choices || []).forEach(function (choice) {
    const option = make("label", "channel-option");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = choice;
    const isConsole = choice === "console";
    input.checked = isConsole || (field.value || []).indexOf(choice) >= 0;
    input.disabled = isConsole;
    option.appendChild(input);
    option.appendChild(make("span", null, choice));
    row.appendChild(option);
    boxes.set(choice, input);
  });
  wrap.appendChild(row);
  wrap.appendChild(helpNode(field));
  const error = errorNode(field);
  wrap.appendChild(error);

  state.entries.set(field.key, {
    field: field,
    container: wrap,
    error: error,
    get: function () {
      const values = [];
      boxes.forEach(function (input, name) {
        if (input.checked) {
          values.push(name);
        }
      });
      if (values.indexOf("console") < 0) {
        values.unshift("console");
      }
      return values;
    },
    set: function (value) {
      const selected = value || [];
      boxes.forEach(function (input, name) {
        input.checked = name === "console" || selected.indexOf(name) >= 0;
      });
    },
  });
  boxes.forEach(function (input) {
    input.addEventListener("change", function () {
      setDirty(true);
    });
  });
  return wrap;
}

function renderFieldBase(field) {
  if (field.type === "secret") {
    return secretField(field);
  }
  if (field.type === "bool") {
    return boolField(field);
  }
  if (field.type === "choice") {
    return choiceField(field);
  }
  if (field.type === "multi") {
    return multiField(field);
  }

  const wrap = make("div", "field");
  const input = field.type === "int" || field.type === "float"
    ? numberInput(field)
    : textInput(field);
  const label = labelled(field, input);
  wrap.appendChild(label);
  wrap.appendChild(input);
  wrap.appendChild(helpNode(field));
  const error = errorNode(field);
  wrap.appendChild(error);

  state.entries.set(field.key, {
    field: field,
    container: wrap,
    error: error,
    get: function () {
      if (field.type === "int") {
        if (input.value === "") {
          return null;
        }
        const number = Number.parseInt(input.value, 10);
        return Number.isNaN(number) ? input.value : number;
      }
      if (field.type === "float") {
        if (input.value === "") {
          return null;
        }
        const number = Number.parseFloat(input.value);
        return Number.isNaN(number) ? input.value : number;
      }
      return input.value;
    },
    set: function (value) {
      input.value = Array.isArray(value) ? value.join(", ") : String(value === null ? "" : value);
    },
  });
  input.addEventListener("input", function () {
    setDirty(true);
    wrap.classList.remove("has-error");
    error.textContent = "";
  });
  return wrap;
}

function renderField(field) {
  const wrap = renderFieldBase(field);
  const control = wrap.querySelector("input, select, textarea");
  if (control) {
    control.setAttribute("aria-describedby", "h-" + field.key + " e-" + field.key);
  }
  const entry = state.entries.get(field.key);
  if (entry && field.default !== null && field.default !== undefined) {
    const reset = make("button", "button button-quiet button-small", "Reset to default");
    reset.type = "button";
    reset.dataset.tip =
      "Puts this field back to its default. Press Save settings to keep the change.";
    reset.title = "Default: " + String(field.default);
    reset.addEventListener("click", function () {
      entry.set(field.default);
      setDirty(true);
    });
    wrap.appendChild(reset);
  }
  if (field.key === "NOTIFY_CHANNELS") {
    wrap.addEventListener("change", toggleChannelFields);
  }
  wrap.dataset.tier = field.tier || (field.advanced ? "expert" : "tune");
  wrap.dataset.tip = tipForField(field);
  return wrap;
}

function toggleChannelFields() {
  const entry = state.entries.get("NOTIFY_CHANNELS");
  if (!entry) {
    return;
  }
  const channels = entry.get() || [];
  const showTelegram = channels.indexOf("telegram") >= 0;
  const showSlack = channels.indexOf("slack") >= 0;
  ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"].forEach(function (key) {
    const field = state.entries.get(key);
    if (field) {
      show(field.container, showTelegram);
    }
  });
  const slack = state.entries.get("SLACK_WEBHOOK_URL");
  if (slack) {
    show(slack.container, showSlack);
  }
}

function renderAdvanced(fields) {
  const box = document.createElement("details");
  box.className = "advanced-box";
  const summary = document.createElement("summary");
  summary.textContent = "Advanced options (" + fields.length + ")";
  box.appendChild(summary);
  const grid = make("div", "field-grid");
  fields.forEach(function (field) {
    grid.appendChild(renderField(field));
  });
  box.appendChild(grid);
  return box;
}

function renderGroups(data) {
  const container = byId("settings-groups");
  clear(container);
  state.entries.clear();

  data.groups.forEach(function (group) {
    const box = document.createElement("fieldset");
    box.className = "group";
    const legend = document.createElement("legend");
    legend.textContent = group.title;
    box.appendChild(legend);
    box.appendChild(make("p", "group-note", group.description));

    const grid = make("div", "field-grid");
    const tune = [];
    const expert = [];
    group.fields.forEach(function (field) {
      const tier = field.tier || (field.advanced ? "expert" : "tune");
      if (tier === "hidden") {
        return;
      }
      if (tier === "expert") {
        expert.push(field);
      } else if (tier === "tune") {
        tune.push(field);
      } else {
        grid.appendChild(renderField(field));
      }
    });
    box.appendChild(grid);
    if (tune.length) {
      const tuneBox = document.createElement("details");
      tuneBox.className = "advanced-box";
      const tuneSummary = document.createElement("summary");
      tuneSummary.textContent = "Fine-tune alerts (optional — " + tune.length + " settings)";
      tuneBox.appendChild(tuneSummary);
      const tuneGrid = make("div", "field-grid");
      tune.forEach(function (field) {
        tuneGrid.appendChild(renderField(field));
      });
      tuneBox.appendChild(tuneGrid);
      box.appendChild(tuneBox);
    }
    if (expert.length) {
      box.appendChild(renderAdvanced(expert));
    }
    container.appendChild(box);
  });
  toggleChannelFields();
}

function collectValues() {
  const values = {};
  state.entries.forEach(function (entry, key) {
    const value = entry.get();
    if (value === null) {
      return;
    }
    values[key] = value;
  });
  return values;
}

async function saveValues(values, options) {
  const opts = options || {};
  const status = byId(opts.statusId || "settings-status");
  setStatus(status, "Saving…", "");
  try {
    const data = await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: values }),
    });
    setStatus(status, data.message || "Saved.", "ok");
    notify("Settings saved", "ok");
    setDirty(false);
    show(byId("settings-applies"), true);
    return data;
  } catch (error) {
    if (error.status === 422 && error.data && error.data.errors) {
      clearErrors();
      let first = null;
      error.data.errors.forEach(function (item) {
        if (item.key && showFieldError(item.key, item.message)) {
          if (!first) {
            first = state.entries.get(item.key);
          }
        } else {
          setStatus(status, item.message, "error");
        }
      });
      if (first) {
        setStatus(status, "Some values need attention — nothing was saved.", "error");
        const input = first.container.querySelector("input, select");
        if (input) {
          input.focus();
        }
      }
    } else if (error.status === 429) {
      setStatus(status, error.data && error.data.message
        ? error.data.message
        : "Please wait a moment before saving again.", "warning");
    } else {
      setStatus(status, error.message, "error");
    }
    throw error;
  }
}

async function submitSettings(event) {
  event.preventDefault();
  const button = byId("settings-save");
  button.disabled = true;
  clearErrors();
  const values = collectValues();
  try {
    await saveValues(values);
    state.entries.forEach(function (entry) {
      if (entry.field.type !== "secret") {
        return;
      }
      const typed = Object.prototype.hasOwnProperty.call(values, entry.field.key);
      if (typed || entry.field.is_set) {
        const pill = byId("pill-" + entry.field.key);
        if (pill) {
          pill.dataset.state = "set";
          pill.textContent = "Set";
        }
      }
      entry.set("");
      entry.field.is_set = typed || entry.field.is_set;
    });
  } catch (error) {
    // saveValues already explained the problem in the form.
  } finally {
    button.disabled = false;
  }
}

async function clearSecret(key, pill, button) {
  button.disabled = true;
  try {
    await saveValues({ [key]: "" }, { statusId: "settings-status" });
    pill.dataset.state = "not-set";
    pill.textContent = "Not set";
    const entry = state.entries.get(key);
    if (entry) {
      entry.set("");
    }
  } catch (error) {
    // The status line already carries the reason.
  } finally {
    button.disabled = false;
  }
}

async function checkSettings() {
  const button = byId("settings-check");
  const panel = byId("settings-check-result");
  button.disabled = true;
  clear(panel);
  show(panel, false);
  try {
    const data = await api("/api/settings/check", { method: "POST" });
    panel.appendChild(make("p", data.ok ? "alerts-only" : "warning", data.message));
    if ((data.warnings || []).length) {
      const list = make("ul");
      data.warnings.forEach(function (warning) {
        list.appendChild(make("li", null, warning));
      });
      panel.appendChild(list);
    }
    if (data.summary && Object.keys(data.summary).length) {
      const pre = document.createElement("pre");
      pre.className = "small";
      pre.textContent = JSON.stringify(data.summary, null, 2);
      panel.appendChild(pre);
    }
    show(panel, true);
  } catch (error) {
    panel.appendChild(make("p", "warning", error.message));
    show(panel, true);
  } finally {
    button.disabled = false;
  }
}

/* ------------------------------------------------------------- news keywords */

async function loadNewsKeywords() {
  try {
    const data = await api("/api/news/keywords");
    renderNewsKeywords(data.items || []);
  } catch (error) {
    setStatus(byId("settings-status"), error.message, "error");
  }
}

function renderNewsKeywords(items) {
  const list = byId("news-keyword-list");
  clear(list);
  const enabled = items.filter(function (item) { return item.enabled; }).length;
  byId("news-keyword-count").textContent =
    items.length + " total · " + enabled + " enabled · " + (items.length - enabled) + " disabled";
  if (!items.length) {
    list.appendChild(make("li", "muted", "No keywords yet."));
    return;
  }
  items.forEach(function (item) {
    const chip = make("li", "news-keyword-row" + (item.enabled ? "" : " is-disabled"));
    const pick = make("input", "news-keyword-pick");
    pick.type = "checkbox";
    pick.value = String(item.id);
    // The checked set mirrors the active rules that actually filter the RSS
    // feed, so an enabled keyword is selected on first render. Users can untick
    // to narrow a Disable / Delete selection without changing its enabled bit.
    pick.checked = Boolean(item.enabled);
    pick.setAttribute("aria-label", "Select keyword " + item.keyword);
    chip.appendChild(pick);
    chip.appendChild(make("span", "news-keyword-label", item.keyword));
    if (item.ticker) {
      chip.appendChild(make("span", "news-tag", item.ticker));
    }
    list.appendChild(chip);
  });
}

function selectedKeywordIds() {
  return Array.from(document.querySelectorAll(".news-keyword-pick:checked"))
    .map(function (box) { return Number(box.value); })
    .filter(function (id) { return Number.isInteger(id); });
}

function allKeywordIds() {
  return Array.from(document.querySelectorAll(".news-keyword-pick"))
    .map(function (box) { return Number(box.value); })
    .filter(function (id) { return Number.isInteger(id); });
}

async function bulkKeyword(action) {
  // Enable means "make every rule active", regardless of the checkbox
  // selection. Disable and Delete still act only on the ticked chips.
  const ids = action === "enable" ? allKeywordIds() : selectedKeywordIds();
  if (!ids.length) {
    setStatus(
      byId("settings-status"),
      action === "enable" ? "No keywords to enable." : "Select at least one keyword first.",
      "error"
    );
    return;
  }
  try {
    for (const id of ids) {
      if (action === "delete") {
        await api("/api/news/keywords/" + id, { method: "DELETE" });
      } else {
        await api("/api/news/keywords/" + id, {
          method: "PUT",
          body: JSON.stringify({ enabled: action === "enable" }),
        });
      }
    }
    loadNewsKeywords();
  } catch (error) {
    setStatus(byId("settings-status"), error.message, "error");
  }
}

async function addNewsKeyword(event) {
  event.preventDefault();
  const keyword = byId("news-keyword").value.trim();
  const ticker = byId("news-ticker").value.trim();
  if (!keyword) {
    return;
  }
  try {
    await api("/api/news/keywords", {
      method: "POST",
      body: JSON.stringify({ keyword: keyword, ticker: ticker }),
    });
    byId("news-keyword").value = "";
    byId("news-ticker").value = "";
    loadNewsKeywords();
  } catch (error) {
    setStatus(byId("settings-status"), error.message, "error");
  }
}

/* ----------------------------------------------------------------- news cache */

function initNewsCache() {
  const holder = byId("news-cache-retention");
  if (!holder) {
    return;
  }
  const custom = byId("news-cache-custom-days");
  const status = byId("news-cache-settings-status");

  function report(text) {
    if (status) {
      status.textContent = text;
    }
  }

  function showRetention() {
    const days = normalizeRetention(localStorage.getItem(retentionKey()));
    holder.querySelectorAll("[data-days]").forEach(function (button) {
      button.setAttribute("aria-pressed", Number(button.dataset.days) === days ? "true" : "false");
    });
    if (custom && !RETENTION_PRESETS.includes(days)) {
      custom.value = String(days);
    }
    report("Cached headlines are removed after " + days + " days.");
  }

  function setRetention(days) {
    localStorage.setItem(retentionKey(), String(normalizeRetention(days)));
    showRetention();
  }

  RETENTION_PRESETS.forEach(function (days) {
    const button = make("button", "button button-quiet button-small", days + " days");
    button.type = "button";
    button.dataset.days = String(days);
    button.addEventListener("click", function () { setRetention(days); });
    holder.appendChild(button);
  });

  if (custom) {
    custom.addEventListener("change", function () { setRetention(custom.value); });
  }
  const clear = byId("news-cache-clear");
  if (clear) {
    clear.addEventListener("click", function () {
      ["india", "world"].forEach(function (region) {
        localStorage.removeItem(cacheKey(region));
      });
      report("Cached news cleared from this browser.");
    });
  }
  showRetention();
}

/* ------------------------------------------------------------- notifications */

async function findChatId() {
  const button = byId("telegram-find");
  const status = byId("telegram-status");
  button.disabled = true;
  setStatus(status, "Asking Telegram for the latest message…", "");
  try {
    const data = await api("/api/notifications/telegram/chat-id", { method: "POST" });
    if (data.ok) {
      const entry = state.entries.get("TELEGRAM_CHAT_ID");
      if (entry) {
        entry.set(data.chat_id);
        setDirty(true);
        try {
          await saveValues();
          setStatus(status, data.message + " Saved.", "ok");
        } catch (saveError) {
          setStatus(
            status,
            data.message + " Press Save settings to keep it.",
            "warning",
          );
        }
      } else {
        setStatus(status, data.message, "ok");
      }
    } else {
      setStatus(status, data.message, "error");
    }
  } catch (error) {
    setStatus(status, error.message, "error");
  } finally {
    button.disabled = false;
  }
}

/* ------------------------------------------------------------------ test alert */

let cooldownTimer = null;

function renderTestAlert(data) {
  setStatus(
    byId("test-alert-status"),
    data.label + " — " + data.detail,
    data.ok ? "ok" : "warning",
  );
  const results = byId("test-alert-results");
  clear(results);
  (data.results || []).forEach(function (result) {
    const item = make("li", result.ok ? "result-ok" : "result-fail");
    const mark = make("span", "result-mark", result.ok ? "✓" : "✕");
    mark.setAttribute("aria-hidden", "true");
    item.appendChild(mark);
    item.appendChild(make("span", null, result.message));
    results.appendChild(item);
  });
  const setup = byId("test-alert-setup");
  clear(setup);
  (data.setup || []).forEach(function (hint) {
    setup.appendChild(make("li", null, hint));
  });
}

function startCooldown(seconds) {
  const button = byId("test-alert-button");
  const status = byId("test-alert-status");
  let remaining = Math.max(1, Math.ceil(Number(seconds) || 10));
  button.disabled = true;
  if (cooldownTimer !== null) {
    window.clearTimeout(cooldownTimer);
  }
  const step = function () {
    if (remaining <= 0) {
      button.disabled = false;
      setStatus(status, "You can send another test now.", "");
      cooldownTimer = null;
      return;
    }
    setStatus(status, "Please wait " + remaining + " more " +
      (remaining === 1 ? "second" : "seconds") + " before another test.", "warning");
    remaining -= 1;
    cooldownTimer = window.setTimeout(step, 1000);
  };
  step();
}

async function sendTestAlert() {
  const button = byId("test-alert-button");
  button.disabled = true;
  setStatus(byId("test-alert-status"), "Sending the test message…", "");
  clear(byId("test-alert-results"));
  clear(byId("test-alert-setup"));
  try {
    renderTestAlert(await api("/api/test-alert", { method: "POST" }));
    notify("Test alert sent — check each channel", "ok");
    button.disabled = false;
  } catch (error) {
    if (error.status === 429 && error.data) {
      renderTestAlert(error.data);
      startCooldown(error.data.retry_after);
    } else {
      setStatus(byId("test-alert-status"), error.message, "error");
      button.disabled = false;
    }
  }
}

/* --------------------------------------------------------------------- load */

function applyReadOnly(container) {
  container.querySelectorAll("input, select, textarea, button").forEach(function (node) {
    node.disabled = true;
  });
}

function renderRecoveryPanel(data) {
  const panel = byId("settings-recovery") || make("div", "notice", null);
  panel.id = "settings-recovery";
  clear(panel);
  if (!data.settings_error) {
    show(panel, false);
    return;
  }
  panel.textContent =
    "Your settings file has a problem. Defaults are shown below, not your saved values. " +
    "Fix the named field first — do not just press Save, or unrelated values will be reset. " +
    data.settings_error;
  const confirm = document.createElement("input");
  confirm.type = "checkbox";
  confirm.id = "reset-all-confirm";
  const confirmLabel = make("label", "small", " I want to reset everything to defaults");
  confirmLabel.htmlFor = confirm.id;
  const reset = make("button", "button button-quiet", "Reset everything to defaults");
  reset.type = "button";
  reset.dataset.tip =
    "Fills every field with its default. Press Save settings to keep the change.";
  reset.disabled = true;
  confirm.addEventListener("change", function () {
    reset.disabled = !confirm.checked;
  });
  reset.addEventListener("click", function () {
    state.entries.forEach(function (entry, key) {
      if (entry.field.default !== undefined && entry.field.default !== null) {
        entry.set(entry.field.default);
      }
    });
    setDirty(true);
    reset.textContent = "Defaults filled in — press Save settings to keep them";
  });
  panel.appendChild(document.createElement("br"));
  panel.appendChild(confirm);
  panel.appendChild(confirmLabel);
  panel.appendChild(document.createElement("br"));
  panel.appendChild(reset);
  const form = byId("settings-form");
  if (form && !panel.parentNode) {
    form.parentNode.insertBefore(panel, form);
  }
  show(panel, true);
}

function applyReadOnlySettings(data) {
  const banner = byId("settings-readonly") || make("p", "notice notice-quiet");
  banner.id = "settings-readonly";
  banner.textContent =
    "Settings are read-only on this hosted page. Run the dashboard on your own PC to change them.";
  const form = byId("settings-form");
  if (form && !banner.parentNode) {
    form.parentNode.insertBefore(banner, form);
  }
  show(banner, data.read_only);
  if (data.read_only) {
    applyReadOnly(byId("page-settings"));
  }
}

async function load() {
  const data = await api("/api/settings");
  state.data = data;
  renderGroups(data);
  applyReadOnlySettings(data);
  renderRecoveryPanel(data);
  state.loaded = true;
  setDirty(false);

  const warning = byId("settings-warning");
  if (data.settings_error) {
    warning.textContent =
      "Your settings need attention: " + data.settings_error +
      " The practice page still works. Follow the recovery choices below.";
    show(warning, true);
  } else {
    show(warning, false);
  }

  const applies = byId("settings-applies");
  applies.textContent = data.applies_notice;
  show(applies, true);

  const warnings = byId("settings-warnings");
  clear(warnings);
  (data.warnings || []).forEach(function (text) {
    warnings.appendChild(make("li", null, text));
  });
  show(warnings, (data.warnings || []).length > 0);
}

export function initSettings() {
  byId("news-keyword-form").addEventListener("submit", addNewsKeyword);
  byId("news-keywords-disable").addEventListener("click", function () { bulkKeyword("disable"); });
  byId("news-keywords-enable-all").addEventListener("click", function () { bulkKeyword("enable"); });
  byId("news-keywords-delete").addEventListener("click", function () { bulkKeyword("delete"); });
  initNewsCache();
  loadNewsKeywords();
  const actions = ["settings-save", "settings-check", "telegram-find", "test-alert-button"];
  actions.forEach(function (id) {
    const button = byId(id);
    if (button) {
      button.dataset.tip = tipForAction(id);
    }
  });
  attachTooltips(document);
  byId("settings-form").addEventListener("submit", submitSettings);
  byId("settings-check").addEventListener("click", checkSettings);
  byId("telegram-find").addEventListener("click", findChatId);
  byId("test-alert-button").addEventListener("click", sendTestAlert);
  const discardBtn = byId("unsaved-discard");
  if (discardBtn) {
    discardBtn.addEventListener("click", function () {
      if (confirm("Discard all unsaved changes?")) {
        setDirty(false);
        load(); // Reload to restore original values
      }
    });
  }
}

export async function onShowSettings() {
  if (!state.loaded || !state.dirty) {
    try {
      await load();
    } catch (error) {
      setStatus(byId("settings-status"), error.message, "error");
    }
  }
}

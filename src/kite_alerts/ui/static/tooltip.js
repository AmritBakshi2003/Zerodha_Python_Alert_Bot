/* Hover hints for the Settings page.
 *
 * The hint is taken from the field's own plain-language help text, so there is
 * only one source of truth. Event delegation on the document means dynamically
 * generated fields get hints without re-binding listeners. The tooltip is
 * hidden on mouseout, and pointer-events: none in CSS stops the hint itself
 * from stealing the hover.
 */

const ACTION_TIPS = {
  "settings-save": "Saves your changes to the settings file.",
  "settings-check": "Checks your settings without changing anything.",
  "telegram-find": "Asks Telegram which chat id belongs to your bot.",
  "test-alert-button": "Sends one labelled test alert through the channels you chose.",
};

export function tipForField(field) {
  const label = String((field && field.label) || "").trim();
  const help = String((field && field.help) || "").trim();
  if (label && help) {
    return label + " — " + help;
  }
  return label || help;
}

export function tipForAction(id) {
  return ACTION_TIPS[id] || "";
}

export function attachTooltips(root) {
  if (!root || root.__kiteTooltipsAttached) {
    return;
  }
  root.__kiteTooltipsAttached = true;
  const tip = document.getElementById("ui-tooltip");
  if (!tip) {
    return;
  }

  root.addEventListener("mouseover", function (event) {
    const node = event.target instanceof Element ? event.target.closest("[data-tip]") : null;
    if (!node || !root.contains(node)) {
      return;
    }
    const text = node.getAttribute("data-tip") || "";
    if (!text) {
      return;
    }
    tip.textContent = text;
    tip.hidden = false;
    const rect = node.getBoundingClientRect();
    const left = Math.max(8, Math.min(window.innerWidth - 320, rect.left));
    tip.style.left = left + "px";
    tip.style.top = Math.min(window.innerHeight - 90, rect.bottom + 8) + "px";
  });

  root.addEventListener("mouseout", function (event) {
    const node = event.target instanceof Element ? event.target.closest("[data-tip]") : null;
    if (!node) {
      return;
    }
    const next = event.relatedTarget;
    if (next && node.contains(next)) {
      return; // still inside the same field
    }
    tip.hidden = true;
    tip.textContent = "";
  });
}

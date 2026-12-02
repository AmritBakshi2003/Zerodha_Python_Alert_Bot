/* Pure, dependency-free toast helpers for UI confirmations.

* The element is #ui-toast in index.html: role="status" aria-live="polite".
* textContent only — no markup injection. Tones: "ok" | "warning" | "error" | "".
* A newer notify() replaces the current toast and resets the auto-hide timer.
* prefers-reduced-motion is respected: no animation, instant show/hide.
*/

export function notify(text, tone = "") {
  const node = document.getElementById("ui-toast");
  if (!node) {
    return;
  }
  node.textContent = text || "";
  node.classList.remove("is-ok", "is-warning", "is-error");
  if (tone) {
    node.classList.add("is-" + tone);
  }
  node.hidden = false;

  if (notify._timer) {
    clearTimeout(notify._timer);
  }
  notify._timer = setTimeout(() => {
    node.hidden = true;
    node.textContent = "";
    notify._timer = null;
  }, 4000);
}

export function createToaster(defaultTone = "") {
  return function (text, tone) {
    notify(text, tone || defaultTone);
  };
}

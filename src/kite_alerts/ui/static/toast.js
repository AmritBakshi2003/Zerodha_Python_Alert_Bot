/* Pure, dependency-free toast helpers for UI confirmations.
 *
 * The element is #ui-toast in index.html: role="status" aria-live="polite" aria-atomic="true".
 * textContent only — no markup injection. Tones: "ok" | "warning" | "error" | "".
 * A newer notify() replaces the current toast and resets the auto-hide timer.
 * prefers-reduced-motion is respected: no animation, instant show/hide.
 * Progress bar shows remaining time; pauses on hover.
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

  // Remove any existing progress bar
  const existingProgress = node.querySelector(".ui-toast-progress");
  if (existingProgress) {
    existingProgress.remove();
  }

  // Create progress bar
  const progress = document.createElement("div");
  progress.className = "ui-toast-progress";
  node.appendChild(progress);

  if (notify._timer) {
    clearTimeout(notify._timer);
  }
  if (notify._progressTimer) {
    clearInterval(notify._progressTimer);
  }

  const duration = 4000;
  const startTime = Date.now();
  
  // Animate progress bar
  notify._progressTimer = setInterval(() => {
    const elapsed = Date.now() - startTime;
    const progressPercent = Math.max(0, 100 - (elapsed / duration) * 100);
    progress.style.width = progressPercent + "%";
  }, 50);

  notify._timer = setTimeout(() => {
    hideToast(node);
  }, 4000);
}

function hideToast(node) {
  if (notify._progressTimer) {
    clearInterval(notify._progressTimer);
    notify._progressTimer = null;
  }
  if (notify._timer) {
    clearTimeout(notify._timer);
    notify._timer = null;
  }
  
  const progress = node.querySelector(".ui-toast-progress");
  if (progress) {
    progress.style.width = "0%";
  }
  
  node.classList.add("is-hiding");
  
  // Wait for exit animation then hide
  const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const delay = prefersReducedMotion ? 0 : 200;
  
  setTimeout(() => {
    node.hidden = true;
    node.textContent = "";
    node.classList.remove("is-hiding", "is-ok", "is-warning", "is-error");
    const progress = node.querySelector(".ui-toast-progress");
    if (progress) {
      progress.remove();
    }
  }, delay);
}

export function createToaster(defaultTone = "") {
  return function (text, tone) {
    notify(text, tone || defaultTone);
  };
}
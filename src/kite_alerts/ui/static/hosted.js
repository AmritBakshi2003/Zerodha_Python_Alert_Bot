/* Hosted (read-only) demo gating for the dashboard.
 *
 * A Vercel deployment has no `.env`, no alert database and no bot process, so
 * the server refuses every mutating route with `403 hosted_read_only`. This
 * module keeps the page honest about that: it shows a banner, defaults the
 * chart to the offline demo replay, never opens the live websocket and hides
 * the controls that would only fail.
 *
 * The functions are pure so Node's test runner can pin them without a browser.
 * Local behaviour is unchanged: when `/api/about` reports `hosted: false`
 * (the default) every helper returns the writable answer.
 */

export const HOSTED_SOURCE_ID = "demo";

export const HOSTED_BANNER_TEXT =
  "Read-only demo deployment: settings, Zerodha login, the watchlist and test " +
  "alerts are disabled here. Run the dashboard on your own PC for those.";

/*: Nav routes that stay usable on a read-only deployment. */
export const HOSTED_ROUTES = ["chart", "dashboard", "practice", "alerts", "help"];

export function isHosted(about) {
  return Boolean(about && about.hosted === true);
}

export function preferredSource(hosted) {
  return hosted ? HOSTED_SOURCE_ID : "nse_delayed";
}

export function sourceAllowed(hosted, sourceId) {
  return !hosted || sourceId === HOSTED_SOURCE_ID;
}

export function shouldOpenLiveStream(hosted, sourceId) {
  return !hosted && sourceId === "kite_live";
}

export function shouldShowWatchlist(hosted) {
  return !hosted;
}

export function navRouteVisible(hosted, route) {
  return !hosted || HOSTED_ROUTES.indexOf(route) >= 0;
}

# Hosted deployment (full app by default)

The dashboard can run on Vercel. It was originally deployed as a **read-only
demo**, but per the owner's decision the demo mode is now **opt-in**: a hosted
deployment runs the **full app** — every page and every route — unless
`KITE_ALERTS_HOSTED=1` is set explicitly.

This page documents both modes and the limits of a serverless filesystem.

## What the deployment answers

| Path | Method | Behaviour in hosted mode |
|---|---|---|
| `/healthz` | GET | `200 {"ok": true, "version": ..., "hosted": true, "python": ...}` |
| `/api/about` | GET | same payload plus `hosted: true`; mutating fields are `false` |
| `/` | GET | the dashboard HTML with the read-only banner |
| `/api/chart/candles` | GET | demo replay (or delayed) candles — never writes |
| `/api/chart/watchlist` | POST / DELETE | `403 hosted_read_only` |
| `/api/settings` | PUT | `403 hosted_read_only` |
| `/api/test-alert` | POST | `403 hosted_read_only` |
| `/api/kite/*` | all | `403 hosted_read_only` (login, token, disconnect, simulator) |
| `/api/notifications/*` | POST | `403 hosted_read_only` |

Storage failures (read-only filesystem, unwritable `.env`) are answered with
`503 {"ok": false, "code": "storage_unavailable", ...}` instead of a bare `500`.

## How demo mode is detected

`src/kite_alerts/ui/hosted.py` is the single source of truth:

* `KITE_ALERTS_HOSTED=1` → **read-only demo** (explicit opt-in only);
* unset, `0`, `false`, `no` or `off` → **full app**, on Vercel or locally.

The `VERCEL`, `VERCEL_ENV` and `VERCEL_URL` variables are **not** used to detect
demo mode any more. They are used only by `ui.security` to decide which
`Host` headers to trust, so the public URL still reaches the app.

## Important limits of the full hosted app

* **No user authentication.** The CSRF cookie is not a login: anyone who can
  load the URL can use the Settings, Connect, watchlist and test-alert pages.
* **Ephemeral storage.** `.env`, `data/chart_watchlist.json`, the SQLite alert
  database and logs are on the function's read-only/ephemeral filesystem.
  Writes that cannot succeed return `503 {"code":"storage_unavailable"}`;
  anything written to `/tmp` disappears with the instance.
* **No bot process.** The alert engine runs on the owner's PC; the hosted
  dashboard shows status/history read-only and cannot run live alerts itself.
* **BYOK.** The Connect page uses the visitor's *own* Kite Connect API key and
  Zerodha login — there is no shared key or stored secret on the platform.

If you want the read-only showcase back, set `KITE_ALERTS_HOSTED=1` as a Vercel
environment variable and redeploy.

## Frontend behaviour

* The top banner (`#hosted-banner`) reads its copy from the about payload.
* The `body` gets the `is-hosted` class, which hides the writable nav routes
  (Settings, Connect), the save bar, the test-alert button and the watchlist
  editor. The chart page itself keeps `nse_delayed`/`crypto_showcase` options
  *locally*; in hosted mode the picker only offers the offline demo source.
* The chart defaults to the `demo` source in hosted mode and never opens the
  `/api/chart/stream` websocket or polls a provider.
* A bookmarked `#/settings` or `#/connect` hash is redirected to `#/chart`.

## Running the checks

```bash
py -3 scripts/probe_hosted.py https://your-deployment.vercel.app   # external probe
py -3 scripts/smoke_hosted.py                                        # in-process smoke
```

## Deploying

1. `vercel.json` ships `src/kite_alerts/ui/static/**` and `config/**` with the
   function and excludes tests/scripts/docs/data/logs.
2. `[tool.vercel] entrypoint = "asgi:app"` in `pyproject.toml` points the Python
   builder at `asgi.py`.
3. The function runs on Python **3.12** (`.python-version`).
4. Point the project's Root Directory at the repository root and set
   `requirements` to **`requirements-hosted.txt`** (the smaller set without
   `kiteconnect`). Keep `requirements.txt` for local runs.

## Known limitations / owner actions

* Which dependency file Vercel installs must be confirmed from the build log;
  the owner should pin one and re-run the deployment.
* The `/api/demo/stream` endpoint is available (read-only replay), but the
  hosted frontend does not open a stream; it polls the demo-backed sources only.
* Live `kite_live` is never offered in hosted mode — there are no credentials.

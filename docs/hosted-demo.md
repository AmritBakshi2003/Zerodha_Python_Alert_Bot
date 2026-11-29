# Hosted (read-only) demo deployment

The dashboard is designed to be *viewed*, not operated, when it runs somewhere
else. This page documents the hosted mode added in phase `H1` and what a
deployment owner has to do to get a working read-only demo.

The deployed instance is a **read-only demo shell**: it has no `.env`, no alert
database and no bot process in the bundle, so it cannot place orders, read
credentials or send notifications. It serves the dashboard, the offline demo
replay and the delayed / showcase chart, and refuses to change anything.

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

## How hosted mode is detected

`src/kite_alerts/ui/hosted.py` is the single source of truth:

* `VERCEL`, `VERCEL_ENV` or `VERCEL_URL` being set → hosted;
* `KITE_ALERTS_HOSTED=1` → forced hosted (used by tests and local rehearsals);
* `KITE_ALERTS_HOSTED=0` → forced off (a local run stays fully writable).

The manual override exists so the browser tests and local rehearsals can drive
the read-only surface without a platform.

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

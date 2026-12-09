# Chart page "new zone" — Phase CH1 design doc (reuse map + plan)

**Scope:** Add a "new zone" to the Chart page. Below ~1100px width, all zones stack vertically.

## Layout (three zones, stacked vertically below ~1100px)

| Zone | Row A | Row B | Notes |
|------|-------|-------|-------|
| Zone 1 (top) | Existing Today alerts + Chart section (unchanged) | — | Reuses existing chart workstation |
| Zone 2 (NEW) | "Live vs projected EOD" (wider, left) \| "Sector boom board" (right) | "Today vs expected EOD" chart grid (full width) | All-new |
| Zone 3 (bottom) | Existing Signal meter \| Watchlist \| Market clock | — | Reuses existing watchlist + clock |

## Reuse map (capability → existing artifact → verdict)

| Capability | Existing function / endpoint / table | Reuse as-is | Needs adapter | MISSING |
|---|---|---|---|---|
| OHLCV candles for a symbol | `ChartService.candles()` (service.py:481), `GET /api/chart/candles` | Yes (candles endpoint) | — | — |
| Live ticks / feed status | `ChartService.live()`, `GET /api/chart/live`, `GET /api/chart/feed-status` | Yes | — | — |
| Market clock (open/close/pre-open) | `ChartService.clock_payload()`, `GET /api/chart/clock` | Yes | — | — |
| Watchlist / top movers | `ChartService.watchlist()`, `GET /api/chart/watchlist` | Yes (movers list) | — | — |
| Change % (session vs session) | `transforms.change_percent()` (transforms.py:170) | — | **BUG FIX needed** — uses first close of latest session as base instead of previous session close | — |
| EMA / RSI / MACD indicators | `indicators/ema.py`, `rsi.py`, `macd.py` | Yes | — | — |
| Opening range (ORB) | `indicators/orb.py` `opening_range()` | Yes | — | — |
| ATR indicator | — | — | — | **MISSING** (no ATR in indicators/) |
| ADX / trend strength | — | — | — | **MISSING** |
| Heikin-Ashi | `transforms.heikin_ashi()` | Yes | — | — |
| Candle resampling | `transforms.resample_candles()`, `resample_bars()` | Yes | — | — |
| IST labels / age text | `transforms.ist_label()`, `age_text()` | Yes | — | — |
| Trading calendar (session state) | `core/calendar.py` `TradingCalendar`, `session_info()` | Yes | — | — |
| Hosted read-only guard | `ui/hosted.py` `write_guard()`, `HostedReadOnlyError` | Yes | — | — |
| Chart rate limiting | `chart_guard()` (routes/chart.py:29) | Yes | — | — |
| Alert store (ui_alert_store) | `MultiSourceAlertStore` + `context.ui_alert_store` | Yes (read-only) | — | — |
| Alert pairs / opt-in | `chart_alert_pairs.js`, `POST /api/alerts/sources` | Yes | — | — |
| News store (sector sentiment) | `news/store.py` `NewsStore.recent(region="india")` | Yes | — | — |
| Sentiment from headlines | `news/sentiment.py` `sentiment_of()` | Yes | — | — |
| Trust badge / score | `news/trust.py` `trust_for()` | Yes | — | — |
| Chart alert markers | `GET /api/chart/alerts` | Yes | — | — |
| Static chart workstation (Lightweight Charts) | `ui/static/chart.js`, `app.js`, `dom.js`, etc. | Yes | — | — |
| **NEW: "Live vs projected EOD" zone** | — | — | — | **MISSING** (new endpoint + UI zone) |
| **NEW: "Sector boom board" zone** | — | — | — | **MISSING** (new endpoint + UI zone) |
| **NEW: "Today vs expected EOD" chart grid** | — | — | — | **MISSING** (new endpoint + UI grid) |
| **NEW: Responsive zone stacking <1100px** | — | — | — | **MISSING** (CSS/media queries) |

## Known pre-existing defect to fix in this phase

`transforms.change_percent()` at `src/kite_alerts/ui/chart/transforms.py:170` computes
change from the first close of the *latest* session instead of the previous session's
close. This causes absurd watchlist percentages (e.g. NIFTY +411%, J&KBANK +24.04%).
Fix: base = previous session close (last close of the day before `latest_day`).

## Design decisions

### New backend endpoints (all under `chart_router` in `ui/routes/chart.py`)

1. `GET /api/chart/zone/projected-eod` — Live vs projected EOD for a symbol.
   - Input: source, symbol, interval
   - Output: current price, projected EOD (based on session progress + trend), projection %, badge
   - Reuses: `candles()`, `clock_payload()`, `change_percent()` (fixed), EMA indicator

2. `GET /api/chart/zone/sector-boom` — Sector boom board.
   - Input: region (default "india"), limit
   - Output: ranked sectors with sentiment score, trend badge, mover count
   - Reuses: `NewsStore.recent(region="india")`, `sentiment_of()`, `trust_for()`, `watchlist()` for movers per sector

3. `GET /api/chart/zone/today-vs-eod` — Today vs expected EOD chart grid.
   - Input: source, symbols (comma-separated), interval
   - Output: per-symbol candle grid data + expected EOD projection
   - Reuses: `candles()`, `clock_payload()`

### New frontend

- New HTML zone section in `ui/static/index.html` (or a new partial) — Zone 2 markup
- New CSS media query: stack zones vertically below ~1100px
- New JS module(s) for zone 2: projected EOD computation, sector board rendering, EOD chart grid

### Alerts-only constraint

No order/trade/position/holdings/GTT code. Zone 2 is read-only display: projected EOD is a diagnostic label, never an alert trigger and never sent to any external channel. Delayed/crypto/demo sources keep their DELAYED/SHOWCASE/DEMO badges.

## Checkpoints

| CP | Goal | Test-first? | Key files |
|----|------|-------------|-----------|
| CP0 | Reuse map + design doc (this file) | N/A | `docs/chart-zone-design.md` |
| CP1 | Fix `change_percent()` bug + failing test | Yes | `transforms.py`, `tests/` |
| CP2 | Add `/api/chart/zone/projected-eod` endpoint + tests | Yes | `routes/chart.py`, `service.py`, `tests/` |
| CP3 | Add `/api/chart/zone/sector-boom` endpoint + tests | Yes | `routes/chart.py`, `service.py`, `news/`, `tests/` |
| CP4 | Add `/api/chart/zone/today-vs-eod` endpoint + tests | Yes | `routes/chart.py`, `service.py`, `tests/` |
| CP5 | Frontend Zone 2 markup + CSS stacking <1100px | Yes | `ui/static/index.html`, `ui/static/*.css` |
| CP6 | Frontend zone 2 JS (projected EOD, sector board, EOD grid) | Yes | `ui/static/*.js` |
| CP7 | Full suite: pytest coverage ≥85%, ruff check+format, black, mypy strict, alerts-only | Yes | All |

## UNVERIFIED

- Whether `NewsStore` is accessible from `UiContext` as `context.news_store` (need to confirm `app.py` wiring)
- Whether `watchlist()` returns per-symbol data that can be grouped by sector (need to confirm symbol→sector mapping exists)
- Whether the frontend static files are served from `ui/static/` via `StaticFiles` mount and how `index.html` is routed
- Whether `py -3` is available on this machine (environment note says Python 3.14 system interpreter)
- Whether the badge/tier/sector mapping for sector boom board needs a sector lookup table (not found in codebase yet)
- Playwright e2e tests require a browser install; may not run in this environment

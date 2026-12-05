# Dashboard & Prediction Engine — Architecture and Operator Guide

This document explains, end to end, how the **Dashboard** page works, how the
**self-learning prediction engine** is implemented, and how every page in the app
connects to it. It is written for both a **software engineer** (who wants the
module map and data flow) and a **trader / investor** (who wants to understand
what each number means and how to read it).

> **Alerts only.** This application never places, modifies or cancels orders and
> never touches positions, holdings or GTTs. Everything described here produces
> *display-only* diagnostics. `tests/test_alerts_only.py` enforces this in CI.

---

## 1. Overview & Architecture

The app is a local, read-only **command center** for market alerts. It runs on
`127.0.0.1:8765`, is free and open source, and makes no external requests except
to public market-data endpoints (NSE delayed candles, Binance public klines, RSS
news). There is no telemetry, no paid service and no hosted proxy.

### 1.1 Component diagram

```mermaid
flowchart LR
    subgraph Browser["Browser (vanilla ES modules, no build step)"]
        UI["app.js router + pages"]
        HERO["Dashboard hero render"]
        QNA["Chart + Q&A flow"]
    end
    subgraph Server["FastAPI app (ui/app.py)"]
        ROUTES["Routers: alerts, chart, news, settings, kite, ..."]
        CTX["UiContext (shared state)"]
    end
    subgraph Engine["Prediction engine (prediction/)"]
        FEAT["extract_features (12)"]
        EOD["grade_eod"]
        RETRAIN["retrain_nightly (LightGBM)"]
        GUARD["guardrails (ADX, alpha, ATR, isotonic, breaker)"]
        CLOCK["autoclock profiles"]
    end
    subgraph Data["SQLite (WAL mode)"]
        ALERTS[("alerts + eod_atr_multiple")]
        CANDLES[("candles_nse / candles_crypto")]
        UIALERTS[("ui_alerts")]
        NEWS[("news_items")]
    end

    UI -->|fetch JSON| ROUTES
    ROUTES --> CTX
    HERO -->|/api/dashboard/hero| ROUTES
    QNA -->|/api/chart/*| ROUTES
    CTX --> EOD
    CTX --> RETRAIN
    EOD --> ALERTS
    RETRAIN --> CANDLES
    RETRAIN --> ALERTS
    FEAT --> RETRAIN
    GUARD --> RETRAIN
    ROUTES --> ALERTS
    ROUTES --> UIALERTS
    ROUTES --> NEWS
```

### 1.2 The three layers

| Layer | Where | Responsibility |
|-------|-------|----------------|
| **Presentation** | `ui/static/*.js`, `index.html`, `styles.css` | Hash-routed pages; the Dashboard polls several read-only APIs every 5 s and renders with `textContent` (no `innerHTML`). |
| **API** | `ui/routes/*.py`, `ui/app.py` | Read-only JSON endpoints. `UiContext` holds shared state (settings, stores, worker). |
| **Prediction** | `prediction/*.py` | Feature extraction, EOD grading, nightly retraining, guardrails, compute profiles. All ML libraries are **optional** and imported lazily. |

---

## 2. Dashboard Page Anatomy

The Dashboard (`#page-dashboard`) is a vertical stack of high-value panels. It is
the only page that contains the Market Signals, Diagnostics and News sections.

Refresh behaviour (`app.js`):

- `startDashboardTimer()` runs a **5-second** `setInterval` for the status,
  bot-alerts, market-signals, news, diagnostics and hero panels.
- Host vitals (`/api/overview/vitals`) poll on a **2-second** timer while the
  dashboard is visible.
- Polling **pauses automatically** when the tab is hidden (`document.hidden`) — a
  zero-bloat browser-compaction measure.

### 2.1 Sections (top to bottom)

| # | Section | DOM id | Data source | What it shows |
|---|---------|--------|-------------|---------------|
| 1 | Bot Alerts | `#bot-alerts-tile`, `#alert-feed`, `#bot-status-*` | `/api/status` + `/api/alerts/history?source=kite_live` | Bot running state, buy/sell counts, delivered Kite alerts (10/page) |
| 2 | Chart Grid | `#chart-grid`, `#chart-add-btn` | client only | User-defined mini charts; `+` opens the add-chart dialog → Q&A flow; an empty-state hint shows until a card is added |
| 3 | Prediction Hero | `#dashboard-hero` | `/api/dashboard/hero` | **Sector Radar**, **Watchlist Picks**, **EOD Projections**, each with an empty-state hint |
| 4 | Diagnostics | `#diagnostics-area` | `/api/alerts/diagnostics` | Health ring + checklist, host vitals, pipeline/delivery and the collapsible Status data panel |
| 5 | Market Signals | `#market-signals-area` | `/api/ui-alerts/today` | Labelled delayed/forex/crypto signals (never merged with bot alerts) |
| 6 | Market & Industry News | `#news-*`, `#news-feed` | `/api/news` | RSS headlines with trust badge + sentiment |

> The former "Status grid" (`#status-card`) and "Today's Alerts"
> (`#today-alerts` / `#alert-tokens`) sections were folded into the single Bot
> Alerts tile; `tests/unit/test_dashboard_redesign.py` asserts those ids stay
> absent.

### 2.2 Prediction Hero — the three professional columns

Rendered by `renderDashboardHero(data)` from `/api/dashboard/hero`:

- **Sector & Investment Scope Radar** (`#sector-items`) — ranks tickers/sectors by
  news **sentiment** (BULLISH +1 / NEUTRAL 0 / BEARISH −1, normalized to 0–100).
  Top 3 shown.
- **High-Potential Watchlist Picks** (`#picks-items`) — symbols scored 0–100 by
  frequency + recency of **model** alerts (`nse_model`, `crypto_model`). Top 3.
- **EOD Projected Point Move** (`#projection-items`) — ATR-scaled ranges derived
  from each symbol's stored `eod_atr_multiple`, tagged as model estimates. Top 3.

The payload is hard-capped (5 tokens, 3 sectors, 3 picks, 3 projections) to stay
under 5 KB. Each column shows a short empty-state hint when it has no rows
(`#sector-empty`, `#picks-empty`, `#projection-empty`), and the chart grid shows
`#chart-grid-empty` until the first card is added.

### 2.3 The `+` → Q&A flow

Clicking `#chart-add-btn` opens a dialog (source · symbol · quantity). On
**Add Chart**, a second dialog asks three questions and stores the answers in
`localStorage` under `qa_prefs_<source>_<symbol>`:

1. **Primary goal** — Scalp trade / Swing hold / Long-term invest / Monitoring
2. **Risk tolerance** — Conservative / Moderate / Aggressive
3. **Timeframe** — Intraday / Daily / Weekly

The preferences travel with the `chart-add` event and are shown on the chart card
(e.g. `🎯 Scalp / Moderate / Intraday`). They are intended to feed model
confidence thresholds and indicator weights, but today they are **display-only**
(see the UNVERIFIED list).

---

## 3. Prediction Model Deep-Dive

All code lives in `src/kite_alerts/prediction/`. **No ML library is imported at
module load** — the feature extractor uses only `pandas`/`numpy`.

### 3.1 The 12 features (`extract_features`)

Given a closed-candle frame, `extract_features()` returns exactly 12 floats, each
normalized to `[0, 1]` (0.5 = neutral). Empty/insufficient frames return all
zeros.

| # | Feature | Meaning (trader view) | How it is computed |
|---|---------|-----------------------|--------------------|
| 1 | `ema_cross_signal` | Fast-vs-slow trend direction | EMA(9) − EMA(21), scaled |
| 2 | `rsi_zone` | Overbought/oversold | RSI(14) / 100 |
| 3 | `macd_signal` | Momentum cross | MACD line − signal line |
| 4 | `orb_value` | Position within opening range | (price − OR low)/(OR high − OR low) |
| 5 | `oi_value` | Open-interest trend | min-max scaled OI (0 if absent) |
| 6 | `atr14` | Volatility | ATR(14) / close |
| 7 | `adx14` | Trend strength | ADX(14) / 100 |
| 8 | `trend_alignment_1h` | Higher-timeframe alignment | price vs EMA(60) |
| 9 | `benchmark_rs` | Relative strength (alpha) | price vs first close |
| 10 | `session_timing` | Time of day | minutes since 09:15 IST / 375 |
| 11 | `news_sentiment` | Headline tone | placeholder 0.5 (neutral) |
| 12 | `alert_momentum` | Recent alert flow | placeholder 0.5 (neutral) |

### 3.2 Cold-start bootstrap (`cold_start_bootstrap`)

Backfills up to **12 months of 15-minute candles** so the model has data on Day 1:

- **NSE** via `yfinance` (`NSE:RELIANCE` → `RELIANCE.NS`), 60-day chunks.
- **Crypto** via **Binance public klines** (`BTC/USDT` → `BTCUSDT`), paginated
  1000 rows/request.
- Stored in SQLite (`candles_nse`, `candles_crypto`) in **WAL mode**.

### 3.3 EOD grading (`grade_eod`, 15:35 IST)

For every symbol with intraday snapshots, fetch the **actual close**
(yfinance for NSE, Binance for crypto) and compute:

```
eod_atr_multiple = (close_price − entry_price) / entry_ATR
```

`entry_ATR` is ATR(14) from the historical candles table using the true-range
formula with Wilder smoothing. The result is written to `alerts.eod_atr_multiple`
— this is the "did the move actually happen, and how big vs. risk?" score.

### 3.4 Nightly retraining (`retrain_nightly`, 16:00 IST)

- Uses **LightGBM** regressors (separate NSE and Crypto models).
- Trains on a **rolling 90-day window**: features = the 12 above, target =
  `eod_atr_multiple`.
- Saves `model_nse.joblib`, `model_nse_scaler.joblib`, `model_crypto.joblib`,
  `model_crypto_scaler.joblib`.
- Target runtime **< 2 seconds** (soft). Falls back to `LinearRegression` if
  LightGBM/sklearn is unavailable or there are < 50 samples.

### 3.5 Accuracy guardrails (Section 10.3)

| Guardrail | Function | Rule |
|-----------|----------|------|
| **Market-regime gate** | `classify_market_regime` | Skip if **ADX < 18** (choppy/sideways) |
| **Benchmark context** | `calculate_benchmark_relative_strength` | Require **alpha ≥ 0** vs NIFTY/BTC |
| **ATR-normalized target** | `calculate_atr_normalized_target` | Scale by **√(remaining / 375)** |
| **Isotonic calibration** | `isotonic_calibrate` | PAV algorithm → 70% means ~70% win rate |
| **Circuit breaker** | `consecutive_loss_circuit_breaker` | Last 20; raise threshold if hit rate < 50% |

### 3.6 Hardware-aware Auto-Overclock (`autoclock.py`)

| Profile | Trigger | Interval | Max symbols | Trees | MC paths | Threshold |
|---------|---------|----------|-------------|-------|----------|-----------|
| **Eco** | Battery or CPU > 75% | 120 s | 10 | 60 | 60 | 0.70 |
| **Sweet Spot** | Plugged in, normal load | 45 s | 25 | 100 | 100 | 0.60 |
| **Overclock** | Plugged in, CPU < 40%, > 4 GB free (or manual) | 15 s | 60 | 180 | 500 | 0.50 |

`compute_compute_profile(...)` picks a profile; `describe_profile(...)` renders a
human summary.

### 3.7 Heuristic signal lanes (`nse_model.py`, `crypto_model.py`)

These are the **display-only** lanes that ship today (no heavy model needed). Each
compares the last close to the recent mean and emits a labelled `SourceAlert`:

- `nse_model` → badge **`DELAYED-MODEL`**, threshold `0.002`.
- `crypto_model` → badge **`SHOWCASE-MODEL`**, threshold `0.004`.

They reuse the audited voting evaluator on already-cached candles — no second poll
loop, no external message.

---

## 4. Page-by-Page Connections

The app is a **hash router** (`app.js`) with 7 routes:
`chart · dashboard · practice · alerts · settings · connect · help`.

```mermaid
flowchart TD
    Chart["Chart page\n(source · symbol · indicators)"]
    Dash["Dashboard\n(hero + signals + news)"]
    Alerts["Alerts\n(history + insights)"]
    Settings["Settings\n(opt-in sources, profiles)"]
    Connect["Connect\n(Kite login)"]
    Practice["Practice\n(DEMO replay)"]
    Help["Help & About"]

    Settings -->|KITE_ALERTS_ALERT_SOURCES / PREDICTION_PROFILES| Dash
    Connect -->|token| Chart
    Chart -->|enable source:symbol| Dash
    Chart -->|+ button → Q&A| Dash
    Dash -->|alert token click| Chart
    Dash -->|view all| Alerts
    Alerts -->|win-rate insights| Alerts
    Practice -.->|never saved| Alerts
```

### 4.1 How opt-in propagates

1. Owner sets `KITE_ALERTS_ALERT_SOURCES` / `KITE_ALERTS_PREDICTION_PROFILES`
   in `.env` (Settings page), **or** clicks **Enable alerts** on a chart pair.
2. `UiContext` resolves the active lanes and the `SourceAlertWorker` evaluates
   only those `source:symbol` pairs.
3. Both Dashboard feeds (Bot Alerts, Market Signals) and the Alerts page inherit
   the same scope — a delayed/crypto signal can never appear as a live bot alert.

### 4.2 Key cross-page links

| From | Action | To |
|------|--------|-----|
| Dashboard chart grid | `+` → source/symbol/qty → Q&A | new chart card on the grid (kept across the 5 s hero poll) |
| Dashboard chart card | `×` | card removed from the grid (client-only) |
| Chart | Enable alerts / Add to watchlist | Dashboard + Alerts scope |
| Dashboard | "view all" | Alerts page (history + insights) |
| Settings | edit sources / profiles | takes effect without restart |
| Practice | replay | never written to history |

---

## 5. API Reference

All endpoints are read-only JSON (mutations require CSRF + same-origin).

| Endpoint | Returns | Used by |
|----------|---------|---------|
| `GET /api/status` | Bot running state + health detail | Dashboard Bot Alerts tile |
| `GET /api/alerts/history?source=&symbol=&side=&page=&page_size=` | Unified labelled history (bot + labelled), 2-day window | Bot Alerts, Alerts page |
| `GET /api/alerts/insights` | Per-symbol win rate, wins/losses, avg ATR multiple, projected vs actual move | Alerts page insights |
| `GET /api/alerts/diagnostics` | Runtime fields (bot, worker, sources, last poll/candles, profiles, reasons, delivery health, store) | Dashboard Diagnostics |
| `GET /api/ui-alerts/today?source=&symbol=&side=&limit=&offset=` | Today's labelled market signals only | Market Signals |
| `GET /api/dashboard/hero` | `{alert_tokens[≤5], sectors[≤3], picks[≤3], projections[≤3]}` (<5 KB) | Prediction Hero (`alert_tokens` is retained in the payload but no longer rendered) |
| `GET /api/news?region=&q=&page=` | Labelled RSS headlines (current month) | News section |
| `GET /api/chart/*` | Candles, symbols, clock, watchlist, alerts | Chart page, chart grid |

### 5.1 `/api/dashboard/hero` payload shape

```json
{
  "alert_tokens": [
    {"source": "crypto_showcase", "symbol": "BTC", "side": "BUY",
     "price": 51420.0, "ts": "2026-11-30T14:10", "badge": "SHOWCASE"}
  ],
  "sectors":    [{"name": "NSE:RELIANCE", "score": 85}],
  "picks":      [{"symbol": "NSE:RELIANCE", "score": 92}],
  "projections":[{"symbol": "NSE:RELIANCE", "range": "2480 to 2540"}]
}
```

---

## 6. Data Flow & Storage

A single SQLite database (WAL mode, `synchronous=NORMAL`) backs the app. Key
tables:

| Table | Columns (abridged) | Written by | Read by |
|-------|--------------------|------------|---------|
| `alerts` | `dedup_key, symbol, side, ts, price, reasons, …, eod_atr_multiple` | bot engine, `grade_eod` | history, insights, hero projections |
| `candles_nse` | `symbol, ts, open, high, low, close, volume` | `cold_start_bootstrap` | `_compute_entry_atr`, retrain |
| `candles_crypto` | same as above | `cold_start_bootstrap` | same |
| `ui_alerts` | `source, badge, market, symbol, side, ts, day, price, reasons, message` | `SourceAlertWorker` | market signals, hero picks |
| `news_items` | `guid, source, region, title, sentiment, badge, tier, score, …` | news worker | sector radar, news feed |

**Retention:** labelled UI alerts keep the current + previous IST day; news keeps
the current calendar month; the bot's own store keeps 365 days for the CLI.
WAL + 90-day prune keeps the file small.

---

## 7. Configuration & Opt-in

| Setting | Purpose |
|---------|---------|
| `KITE_ALERTS_PREDICTION_PROFILES` | Comma list of model lanes to activate (`nse_model`, `crypto_model`). Empty = none. |
| `KITE_ALERTS_ALERT_SOURCES` | Labelled chart-alert sources to enable (e.g. `nse_delayed,crypto_showcase,forex`). |
| `KITE_ALERTS_NOTIFY_SOURCES` | Which of those may raise an in-app notification (external channels never used for labelled sources). |
| `localStorage.qa_prefs_<source>_<symbol>` | Per-pair Q&A answers (goal / risk / timeframe); display-only today — they do not yet feed the model |

All ML libraries (`lightgbm`, `scikit-learn`, `pandas-ta`, `ccxt`,
`NeuralForecast`, `freqtrade`) are **optional** — nothing is imported or run
unless the owner opts in.

---

## 8. Constraints & Non-Goals

- **Alerts only — no order/trade/position/holdings/GTT code, ever.** Enforced by
  `tests/test_alerts_only.py` across `.py`, `.js`, `.html`, `.css`.
- **No change to the five signal rules** (EMA, RSI, MACD, ORB, OI) or evaluator
  semantics. Model signals are *additional* labelled lanes.
- **Delayed / crypto / simulated data is display-only** and labelled
  (`DELAYED`, `SHOWCASE`, `DEMO`, `DELAYED-MODEL`, `SHOWCASE-MODEL`). It never
  reaches external notification channels.
- **No secrets in git or logs.** BYOK — users run their own Kite Connect app.
- **Free and open source.** No paid service, no hosted proxy, no telemetry.
- **One phase per branch**, failing-first tests, all CI gates green.

### UNVERIFIED

- Live behaviour of LightGBM/skforecast/NeuralForecast on real market data
  (needs live data + training; out of scope here).
- Features 11/12 (`news_sentiment`, `alert_momentum`) are still neutral
  placeholders, and the Q&A answers are display-only (not yet model inputs).
- Cold-start bootstrap against live yfinance/Binance (network-dependent; tested
  with mocks only).
- H2 Vercel hosted deployment (500 errors) — separate, owner-side.

---

## 9. Glossary

| Term | Meaning |
|------|---------|
| **ATR (Average True Range)** | Average size of a candle's true range over N periods; a volatility measure. Used to scale targets so forecasts are comparable across quiet/volatile months. |
| **ADX (Average Directional Index)** | 0–100 trend-strength indicator. Below ~18 = choppy/sideways (signals skipped). |
| **EMA** | Exponential Moving Average — weights recent prices more. |
| **RSI** | Relative Strength Index — 0–100 momentum oscillator; >70 overbought, <30 oversold. |
| **MACD** | Moving Average Convergence Divergence — trend/momentum via EMA differences. |
| **ORB (Opening Range Breakout)** | The high/low of the first N minutes; a breakout above/below is a signal. |
| **OI (Open Interest)** | Number of open futures/options contracts; rising OI + price = trend confirmation. |
| **EOD** | End of day. EOD grading compares an intraday entry to the actual close. |
| **eod_atr_multiple** | `(close − entry) / entry_ATR` — how many ATRs the move was; the model's training target. |
| **Alpha / Relative Strength** | A symbol's return minus its benchmark's return (NIFTY for NSE, BTC for crypto). |
| **Isotonic calibration** | A monotonic mapping that makes a model's "70%" actually mean a ~70% historical win rate. |
| **Circuit breaker** | Raises the confidence bar after a run of losses to avoid forced guesses. |
| **LightGBM** | Open-source gradient-boosted tree library used for the nightly regressor. |
| **Auto-Overclock** | Hardware-aware controller that scales compute (Eco / Sweet Spot / Overclock) to spare CPU/RAM. |
| **WAL mode** | SQLite Write-Ahead Logging — concurrent reads while writing; keeps the DB compact. |

---

*This dashboard is served entirely from this computer. No CDN, no external fonts,
no analytics and no telemetry. Not investment advice.*
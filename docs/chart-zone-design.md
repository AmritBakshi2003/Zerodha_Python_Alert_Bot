# Chart page "new zone" — design and reuse map (CH1)

Status: **CP0–CP5 + CP7** on branch `feat/chart-new-zone`.
This page is **alerts only**. Nothing here places, modifies or cancels orders,
and no new code imports the notifier or an alert writer.

## Layout contract

Top to bottom on `#page-chart`:

1. Existing chart strip + Latest alerts details + existing Chart panel (unchanged).
2. New zone:
   * row A: **Live vs projected EOD** (wider) | **Sector boom board**
   * row B: **Today vs expected EOD** chart grid (full width)
3. Existing **Signal meter | Watchlist | Market clock (IST)** (unchanged, moved below the new zone).

Below 1100 px the new zone stacks vertically (CSS grid media query).

## Verified reuse map

Every row was checked by reading the code (paths relative to `src/kite_alerts/`).

| Capability | Existing function/endpoint (file:line) | Decision |
|---|---|---|
| Session window, remaining minutes, holidays, half sessions | `core/calendar.py:134` `TradingCalendar`, `:178` `window_for`, `:201` `session_minutes_elapsed`, `:206` `session_info`, `:317` `next_open` | **reuse as-is** |
| Candle type / epoch | `ui/chart/types.py:9` `Candle` | reuse as-is |
| Change percent | `ui/chart/transforms.py:170` `change_percent` — used the **first close of the latest session**, which produced NIFTY +411% | **fixed in place** |
| Candle sanity | none | **added `filter_candle_sanity`** |
| Indicator frame (EMA/RSI/MACD/ORB) | `ui/chart/service.py:78` `indicator_frame` | reuse as-is |
| Signal meter (five rules) | `ui/chart/service.py:123` `build_signal`, `:106` `SignalMeter` | reuse as-is (rules untouched) |
| Chart candles / watchlist / clock | `ui/chart/service.py:481` `candles`, `:809` `watchlist`, `:673` `market_clock`, `:721` `clock_payload` | reuse + sanity filter |
| Provider cache / TTL / stale | `ui/chart/sources.py:202` `DelayedNSESource` (`ProviderCache(ttl=8.0)` at `:210`) | reuse |
| Alert markers for a chart | `ui/routes/chart.py` `GET /api/chart/alerts`; `ui/multi_source_alerts.py` | reuse |
| Alert history win rate | `ui/history.py:262` `alert_insights` (`symbol_insights`) | reuse |
| ATR / ADX maths | inline in `prediction/engine.py:126-160` inside `extract_features` | **extracted to `indicators/atr.py`, `indicators/adx.py`** (D6) |
| ADX regime gate | `prediction/engine.py:827` `classify_market_regime` (ADX < 18 → choppy) | reuse as-is |
| ATR-normalized target / sqrt time | `prediction/engine.py:863` `calculate_atr_normalized_target` | reuse the sqrt-time idea; projection has its own range maths |
| Benchmark relative strength | `prediction/engine.py:844` `calculate_benchmark_relative_strength` | reuse as-is |
| Isotonic calibration | `prediction/engine.py:889` `isotonic_calibrate` | reuse for Tier 1 confidence only |
| Consecutive-loss breaker | `prediction/engine.py:975` `consecutive_loss_circuit_breaker` | reuse as-is |
| EOD grading / target | `prediction/engine.py:241` `grade_eod`, `eod_atr_multiple` schema at `:220` | reuse as read-only input for Tier 1 |
| Model training / metadata | `prediction/engine.py:393` `retrain_nightly`, `:611` `cold_start_bootstrap`, `:645/:657` `candles_nse/candles_crypto` | inspect only; **no training or writes** |
| Prediction profiles | `prediction/profiles.py` `PREDICTION_PROFILES` (`nse_model`, `crypto_model`) | reuse metadata |
| News items | `news/store.py:45` `NewsStore.recent`, `:133` `count` | reuse |
| News sentiment | `news/sentiment.py:45` `sentiment_of` (small keyword list) | reuse in adapter; **not fixed here** |
| News trust | `news/trust.py:13` `trust_for` | reuse; ignore low trust |
| News routes | `ui/routes/news.py` | reuse (no changes) |
| Sector radar (existing) | `ui/routes/alerts.py:50` `_compute_sector_radar` — **news-only**, no price/breadth | **adapter only**, not as-is |
| EOD projection (existing) | `ui/routes/alerts.py:116` `_compute_eod_projections` — `price * 0.02` crude string, dashboard hero | **not reused**; Dashboard untouched |
| Dashboard hero | `ui/routes/alerts.py:524` `/api/dashboard/hero` | out of scope |
| Chart watchlist client state | `ui/static/chart.js:118-157` localStorage helpers | reused; grid items are the watchlist |
| Chart-grid items / Q&A prefs | **not present** (`chartGrid`, `qa_prefs_*` absent) | **MISSING**, Q&A out of scope (D1) |
| Help registry | **not present** | **added `static/help/chart-zone.json`** (D8) |
| Hosted mode / write guard | `ui/hosted.py` `is_hosted`, `write_guard`; `/tmp` scratch in `ui/app.py:409-434` | reuse as-is |
| Symbol resolution / safety | `ui/chart/symbols.py` `resolve_nse_symbol`, `is_safe_symbol`, `all_nse_symbols` | reuse |
| NSE master list | `config/nse_symbols.csv`, loaded by `ui/chart/symbols.py:26` | reuse |

## Decisions D1–D9

* **D1** Grid items are the existing chart watchlist. Up to 6 pinned symbols,
  first 6 by default. Pinning/order uses one new localStorage key written in the
  same style as `chart.js`. No server storage. Q&A goal/risk/timeframe chips are
  out of scope.
* **D2** CP0–CP5 + CP7 + the minimal help registry. **CP6/4E snapshots deferred**
  (no snapshot store, no projection-snapshot flag).
* **D3** "Today alerts" = the existing chart strip and latest-alerts details.
* **D4** Tier 1 (`MODEL ESTIMATE`) requires a real model file with metadata
  (`trained_at`, `n_samples`), ≥50 graded samples, beating naive baselines on
  stored graded results, and no placeholder input. Features 11/12 are
  placeholders, so Tier 1 does not appear today. No training or model writes.
* **D5** `config/sectors.yaml` ships a Nifty-50-style default in the app symbol
  format with `as_of` and a "verify against NSE" comment. No scraping.
  Unresolvable symbols reduce coverage.
* **D6** ATR/ADX moved to `indicators/atr.py` and `indicators/adx.py`; a
  characterization test pins `extract_features` before/after.
* **D7** Non-NSE sources: projection state `unsupported` (no cone). Sector board
  shows crypto/forex as separate info-only tiles (change only, no score/badge).
* **D8** `static/help/chart-zone.json` keyed by `data-help-id`, with `title`,
  `what`, `data_source`, `status`, `where_used`. Tests enforce both directions.
* **D9** Recorded follow-ups (not fixed here): feature 9 of `extract_features`
  does not call `calculate_benchmark_relative_strength`; the Dashboard hero's EOD
  projection is a crude string and its sector radar is news-only. A later
  Dashboard PR should relabel or replace them.

## Projection method (Tier 0)

`ui/chart/projection.py`:

* centre = current price, **no drift**;
* sigma = MAD-robust standard deviation of 5-minute log returns over the last
  10 sessions (`1.4826 * median(|r - median(r)|)`);
* half-width = `z * sigma * sqrt(remaining_bars)`, `z=1.2816` (80%),
  `z=0.6745` (50%);
* remaining bars from the real calendar/session window, including weekends,
  holidays and half sessions; zero remaining → zero-width bands;
* self-check: for up to 30 earlier sessions, build the 80% range at 11:00 and
  13:30 IST using only earlier data, then test the actual close. Below 20
  sessions the panel says "not enough history";
* states: `ok`, `opening`, `range_only`, `choppy`, `insufficient_data`,
  `market_closed`, `stale`, `unsupported`, `unavailable`;
* guardrails: ADX gate, benchmark alpha, 1-hour alignment, loss breaker.

Limits stated honestly: no intraday seasonality, no jump modelling; the range is
a volatility envelope, not a forecast.

## Sector scoring

Equal-weighted **median** change vs previous close, breadth (share up), relative
strength vs NIFTY, coverage. Rank = mean percentile rank of momentum, breadth and
RS. Requires ≥5 sectors with data. News tone weight ≤15%, only when ≥2 distinct
sources agree, word-boundary re-check, low-trust items ignored, labelled
"keyword tone, low confidence". `BOOMING` requires rank 1–2, score ≥ threshold,
breadth ≥60% and coverage ≥3. Otherwise `LEADING` or no badge. Crypto/forex are
separate info-only tiles.

## Help registry / data-help-id

The JSON registry is loaded by `static/chart_zone.js` and tested by
`tests/unit/test_chart_zone_help.py`. Each new panel, chip and metric carries a
stable `data-help-id`; the registry explains what it does, where the data comes
from, and whether it is live, partial or a placeholder.

## Follow-ups / open risks

* Model files and graded samples are not present in this repo, so Tier 1 is
  dormant by design.
* The delayed provider has no true multi-symbol batch API; `SectorService` uses
  one cached, single-flight refresh with a hard 60-symbol cap and a ≥60 s TTL,
  then serves stale-while-revalidate on rate limiting.
* `config/sectors.yaml` constituents must be verified against NSE by the owner.
* Real provider/RSS, real Kite/Upstox, real Vercel and real browser appearance
  are UNVERIFIED in this change (see the PR report).

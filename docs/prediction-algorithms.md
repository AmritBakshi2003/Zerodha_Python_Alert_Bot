# Prediction-algorithm alert profiles — research and guardrails (P16)

This document records the open-source building blocks for **optional** model-based
alerts, and the constraints that must hold before any of them is wired in. It is a
research/guardrail phase: **no model is imported or run yet** (P17/P18 will do that
behind explicit opt-in).

## Why these libraries

| Market | Library | Use | Constraint |
|---|---|---|---|
| NSE | `yfinance` | Already used by Delayed NSE for candles; source of OHLCV for features | Unofficial, delayed data; never presented as live |
| NSE | `pandas-ta` | Indicator/feature engineering (extra overlays beyond the five rules) | Must not change the existing rule semantics |
| NSE | `skforecast` | Optional time-series forecast as an extra signal | Model output is an advisory vote, never an order |
| Crypto | `ccxt` | **Data endpoints only** for public OHLC across exchanges | No account/API key required for public data; never call trading endpoints |
| Crypto | `NeuralForecast` | Optional forecast signal on OHLC | Advisory only |
| Crypto | `freqtrade` | Strategy/indicator ideas as a **reference only** | Never import its execution or exchange-order modules |

All of the above are free and open source. No paid service, hosted proxy or
telemetry is introduced.

## Hard constraints

- **Alerts only — no order APIs.** No `place_order`, `create_order`, cancellation,
  position or holdings calls, and no `freqtrade`/`ccxt` execution paths. A scan of
  the `prediction` package enforces this in CI.
- **Opt-in only.** `KITE_ALERTS_PREDICTION_PROFILES=nse_model,crypto_model` enables
  profiles; no profile is active by default.
- **Distinct labels.** Model alerts use `DELAYED-MODEL` / `SHOWCASE-MODEL` badges so
  they can never be mistaken for the existing rule-based `DELAYED` / `SHOWCASE`
  alerts or for `LIVE` Kite alerts.
- **Display-only by default.** Model alerts are written to the labelled UI alert
  lane only. They never reach external notification channels unless a separate,
  explicit future decision is made.
- **No changes to the five rules.** The existing evaluator and its characterization
  tests stay untouched; model signals are additional profiles, not replacements.

## Phasing and current status

- **P16 (merged):** metadata, opt-in switch, settings key, guardrail tests,
  this research record.
- **P17/P18 (metadata merged; model libraries not shipped):** the planned
  `pandas-ta`/`skforecast` and `ccxt`/`NeuralForecast` research profiles have not
  been implemented as library-backed models. In their place, the opt-in flags now
  activate labelled **heuristic signal lanes** through the existing audited
  voting evaluator and cached candles of the underlying market (`A3`). They are
  display-only, cost no extra poll loop, and never send an external message.
  A future phase may swap the heuristic for a trained model behind the same
  `SOURCE_PROFILES` contract.

Each phase gets its own branch, failing-first tests and PR, and stops for approval.

## UNVERIFIED

- Runtime behaviour of `skforecast` / `NeuralForecast` on live data (needs live
  market data and model training; out of scope for P16).
- Whether `ccxt` public OHLC shapes match our candle normaliser across all
  exchanges; P18 will verify with network-free fixtures first, then a manual
  smoke check.

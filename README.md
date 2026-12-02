[![CI](https://github.com/AmritBakshi2003/Zerodha_Python_Alert_Bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AmritBakshi2003/Zerodha_Python_Alert_Bot/actions/workflows/ci.yml)

# Kite Alerts — a trade **alert** assistant

Kite Alerts watches the market and tells you when its rules see a possible **BUY** or **SELL** opportunity. Each alert comes with a short, plain-English reason, for example:

```
🟢 BUY NSE:INFY @ 1,842.40 [10:07] — EMA fast crossed above slow; RSI 68.2 in bullish zone; MACD above signal
```

**It never trades.** It cannot place, change or cancel an order. It cannot see your bank, your holdings or your password. It only reads market data you allow it to read, and it only sends messages (to your terminal, Telegram, Slack or email). A mechanical check scans the whole project on every commit to make sure no trading commands ever appear.

> This is a tool for getting ideas, not financial advice. The built-in rules are examples, not a proven strategy. Test them before you rely on them.

---

## What you can do with it

| Goal | Where to do it |
|---|---|
| Get alerts while the market is open | Run the **bot** on your computer (`kite-alerts run`) |
| See charts, settings and past alerts in a browser | Open the **dashboard** (`kite-alerts ui --open`) |
| Try the idea without an account or internet | Run the offline **demo** (`kite-alerts demo`) or the Practice page |
| Look at the public demo website | https://zerodha-python-alert-bot.vercel.app/ (read-only unless you opt in to chart alerts) |

Everything runs free and open source. There is no paid service, no hosted proxy and no telemetry. You bring your own Zerodha Kite Connect app; this project never shares an API key and never charges you.

---

## Before you start (what you need)

- **Python 3.10–3.14** on your computer.
- A **Zerodha Kite Connect app** of your own for live data. Creating it is free; live market data requires a paid Zerodha plan. The login is done on Zerodha's own website — this app never asks for your password or OTP.
- Optional: a Telegram bot, Slack webhook or email account if you want alerts on your phone. The terminal channel works with no setup.

You can install and try the demo without any of the above.

---

## Get started in five minutes

Open a terminal in this folder and run:

```bash
python -m venv .venv
# Activate it:
#   macOS/Linux:  source .venv/bin/activate
#   Windows:      .venv\Scripts\activate
pip install -e ".[dev]"

kite-alerts demo          # see the idea work offline, no account needed
kite-alerts config-check  # check your settings file (redacts secrets)
```

To go live:

1. Copy `.env.example` to `.env` and fill in your own `KITE_API_KEY` and `KITE_API_SECRET` (never commit `.env`).
2. Add the symbols you want to watch, for example `SYMBOLS=NSE:INFY,NSE:TCS`.
3. Run `kite-alerts login` once each trading morning (Kite tokens expire around 06:00 IST).
4. Run `kite-alerts run` during market hours. Press Ctrl-C to stop.

Alerts appear in the terminal by default. To receive them on your phone, tick Telegram/Slack/email on the dashboard's **Settings** page and press **Send test alert**.

---

## The dashboard (the browser page)

Start it with:

```bash
kite-alerts ui --open
```

It opens at `http://127.0.0.1:8765` and works only on your own computer. Use `kite-alerts ui --simulate-kite --open` to try the live-looking chart without an account.

The sidebar has seven pages:

- **Chart** — the main workspace. Pick a data source and a symbol, change the timeframe or chart style, and turn indicators on or off. A badge always tells you what the data really is: `LIVE` (your Kite account), `DELAYED` (unofficial, delayed NSE), `SHOWCASE` (crypto, not NSE), `DEMO` (made-up practice day) or `SIMULATED` (test ticks).
- **Dashboard** — is the bot running? How many BUY/SELL alerts today? What were the latest alerts?
- **Practice** — replay a made-up day through the *real* alert logic. Nothing is saved to your alert history.
- **Alerts** — past alerts, newest first, filterable by symbol, side and source. The page can only read the database, never change it.
- **Settings** — change rules, cooldowns and notification channels without editing files by hand. Bad values are rejected and your old file is left untouched.
- **Connect** — a guided, four-step setup for your own Kite Connect app. Zerodha handles the login; this app never sees your password.
- **Help** — version, first-day checklist and troubleshooting.

### Alerts on the chart (optional)

By default the chart only *draws* prices. If you want labelled BUY/SELL markers on the chart and rows in the Alerts page from **Delayed NSE** or **Crypto showcase**, opt in by adding this to `.env`:

```
KITE_ALERTS_ALERT_SOURCES=nse_delayed,crypto_showcase
KITE_ALERTS_NOTIFY_SOURCES=nse_delayed
```

Then restart the dashboard. The first list enables the alerts; the second list decides which ones also pop up an in-app note. These alerts are display-only — they are never sent to Telegram, Slack or email, and they are always labelled with their source and market. On the public website these settings must be set by the site owner; the demo resets at the end of each day and keeps at most the last two days of labelled history.

Charts offer a picker of commonly watched NSE equities and indices plus a range of crypto pairs. Pressing **Enable alerts for this chart** on the Chart page opts just that **source+symbol pair** into the alert lane. Selecting a chart or adding it to the watchlist does not opt it in, and unselected combinations are never evaluated or shown in the dashboard's Market Signals feed or the Alerts page. The watchlist is user-curated: it shows only the charts you add, so nothing extra is downloaded. A whole-source `.env` opt-in above still works for a source with no per-pair selections. See [docs/data-sources.md](docs/data-sources.md) for what each source really means, its limits and its licences.

---

## What an alert means

Five simple rules vote on each completed one-minute candle: EMA cross, RSI zone, MACD, opening range, and open interest. An alert is raised when enough rules agree and **none disagree**. A rule that cannot be calculated (for example, open interest for an equity) simply drops out — it never blocks an alert by being missing. There is a cooldown so the same side does not repeat too quickly.

A real alert line looks like the example at the top of this page. The reason text shows exactly which rules agreed.

---

## Market & Industry News

The Dashboard shows a free, near-real-time news section with **India** and **World** tabs, 10 headlines per page and a **Refresh news** button for an on-demand fetch. Each headline carries a matched keyword/ticker tag, sentiment, a source-trust badge and a link to the original source. Add or edit keywords in **Settings → Market News keywords**; changes apply on the next poll, no restart needed. See [docs/market-news.md](docs/market-news.md). It is informational only — news never creates an alert or a trade.

## Troubleshooting

| What you see | What to do |
|---|---|
| Zerodha says **Redirect URL mismatch** | Copy the exact URL shown on the Connect page into your Kite app, including the port. |
| **Token expired — reconnect** | Kite tokens expire around 06:00 IST. Run `kite-alerts login` again (and press Connect again in the dashboard). |
| **Your Kite plan has no market data** | The login worked, but live quotes need a paid plan. The delayed chart still works. |
| **Port 8765 is in use** | Start with `kite-alerts ui --port 8766` and update the redirect URL in your Kite app. |
| A settings change did not stick | The value was invalid; the error names the field. Your previous `.env` is kept as a backup. |
| The chart says "Something went wrong" and keeps old data | A provider was briefly unavailable. The chart keeps the last data and retries automatically; if it persists, switch source or reload. |
| Telegram "Find my chat id" finds nothing | Open your bot in Telegram, press Start, then try again. |

---

## Technical reference (for the curious)

- [docs/data-sources.md](docs/data-sources.md) — where each chart's data comes from, delay, rate limits and licences.
- [docs/live-feed.md](docs/live-feed.md) — how the Kite websocket feed works, and a checklist for your first live session.
- [docs/hosted-demo.md](docs/hosted-demo.md) — how the public website is deployed, what is read-only, and the opt-in chart alerts.
- [docs/ROADMAP.md](docs/ROADMAP.md) — how the project was built.
- [IMPLEMENTATION.md](IMPLEMENTATION.md) — the authoritative status register of every phase and finding.
- [AGENTS.md](AGENTS.md) — the rules contributors must follow (alerts only, no secrets, one phase per branch).

Commands:

| Command | Purpose ||---|---|
| `kite-alerts demo` | Offline example; no account, no network. |
| `kite-alerts config-check` | Validate `.env`; prints only redacted values. |
| `kite-alerts login` | Get today's Kite access token. |
| `kite-alerts run` | Start live alerting (Ctrl-C to stop). `--duration N` stops after N seconds. |
| `kite-alerts ui` | Start the local dashboard. `--open`, `--port`, `--simulate-kite` are useful options. |
| `kite-alerts replay --csv PATH` | Replay recorded candles through the same alert engine (analysis only). |

### Scripting the dashboard (curl)

State-changing endpoints require the session token. A script first reads `/api/about`
(keeping the cookie jar), then sends that token back in `X-Kite-Alerts-CSRF`:

```bash
curl -s -c cookies.txt http://127.0.0.1:8765/api/about
curl -s -b cookies.txt -X POST \
  -H "X-Kite-Alerts-CSRF: <csrf_token from the JSON>" \
  http://127.0.0.1:8765/api/test-alert
```

Developer checks: `pytest --cov=kite_alerts`, `ruff check`, `black --check`, `mypy src/kite_alerts`, `npm test`, and the alerts-only guard. See `AGENTS.md` before contributing.

**Your data stays yours.** The project writes only `.env` (with up to five timestamped backups), the alert database and log files — all in your own folder, all ignored by Git. Secrets are write-only in the dashboard: it can tell you whether a key is set, but never shows the value.

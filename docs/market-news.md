# Market & Industry News (free, live RSS)

The dashboard can show near-real-time public headlines on the **Dashboard** page,
split into **India** and **World** tabs. It is informational only — it never
trades and never sends an alert from a headline.

## Sources (fixed allowlist, no user-supplied URLs)

| Source | Region | Tier | Note |
|---|---|---|---|
| Economic Times RSS | India | 2 | Established financial press |
| Mint Markets RSS | India | 2 | Established financial press |
| NSE announcements (Google News RSS query) | India | 3 | Aggregator; direct NSE RSS unavailable from this machine |
| Moneycontrol (Google News RSS query) | India | 3 | Aggregator; direct feed returned 403 |
| Reuters / Global Macro (Google News RSS query) | World | 3 | Aggregator |

"Zero-delay" means *near-real-time*: the worker polls every 30 s; RSS is not a
push feed. No paid service, API key or telemetry is used.

## How it works

1. An `asyncio` worker (`news/worker.py`) fetches fixed RSS URLs with `aiohttp`;
   `feedparser.parse` runs in `asyncio.to_thread` so it never blocks the event
   loop. The dashboard process owns it — the bot's trading loop is untouched.
2. Headlines are funnelled through live keywords/tickers stored in SQLite
   (`news_keywords` table). Edit them on the **Settings → Market News keywords**
   panel; changes apply on the next poll without a restart.
3. Rows are deduplicated by GUID and rate-limited per ticker (5 min default).
4. Each row carries sentiment (`BULLISH` / `BEARISH` / `NEUTRAL`), a source-tier
   trust badge (`VERIFIED` / `MEDIUM` / `LOW` + 1–100 score), matched tags and
   the original source link. Cross-source corroboration raises the score.
5. Only the **current calendar month** is shown: on 30 Nov 2026 the window is
   1–30 Nov. Older headlines are not stored, not returned by `/api/news`, and
   pruned from the database.

## Controls

- `KITE_ALERTS_NEWS=0` disables the worker (useful in tests).
- Hosted deployments have no persistent filesystem: the news store falls back
  to writable scratch space and does not survive instance restarts. A cold
  instance therefore fetches once on the first `/api/news` request (throttled
  to at most one fetch a minute per instance) so the feed is populated even
  though the lifespan worker is cancelled when a response ends. Rows remain
  ephemeral and are labelled as live RSS, never as a bot alert.

## UNVERIFIED

- Long-term feed availability and provider rate limits (feeds were verified once
  live in Nov 2026).
- Sentiment is a simple lexicon, not a trained model; trust is a source-tier
  heuristic, not editorial verification.

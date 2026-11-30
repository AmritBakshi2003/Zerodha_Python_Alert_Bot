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
   panel; changes apply on the next poll without a restart. Rules render as
   compact selectable chips with a enabled / disabled / total counter. The tick
   set mirrors the active rules: enabled keywords are ticked by default, and
   unticking narrows a Disable / Delete selection without changing that rule's
   enabled bit. **Enable all** makes every rule active regardless of the tick
   set; Disable selected and Delete selected act only on ticked chips. A curated
   set is preloaded on first run; growing it is versioned so existing stores
   gain only new rules and never restore a deleted one.
3. Rows are deduplicated by GUID and rate-limited per ticker (5 min default).
4. Each card shows the headline alone on the first line; time, matched tags,
   sentiment, an `Authenticity: <badge> <score>%` label and the portal follow on
   a second line. The badge is a **source-tier trust heuristic** (publisher tier
   plus cross-source corroboration), not editorial fact-checking — the label's
   tooltip says so. Cross-source corroboration raises the score.
5. Only the **current calendar month** is shown: on 30 Nov 2026 the window is
   1–30 Nov. Older headlines are not stored, not returned by `/api/news`, and
   pruned from the database.

## Dashboard search and browser cache

The Dashboard news section has a search box beside the India/World tabs and
curated one-click presets ("Top gold news", "IPO news", "RBI news", "Market
rally", FII/DII, earnings, inflation). A preset fills the search term; search
and presets filter the headlines already cached in this browser by title,
ticker, matched keyword, sentiment and source. They do **not** add a new URL or
query a paid service — the five source URLs above remain a fixed allowlist.

Fetched headlines are kept in the browser's `localStorage` under versioned,
per-region keys. The dashboard draws the cached copy immediately, then refreshes
it from `/api/news` in the background, so the feed stays readable offline.
Cache entries carry their first-seen timestamp. Settings → News cache offers
**30 / 60 / 90 day** presets plus a custom 1–365 day value for automatic removal,
and a **Clear cached news now** button for manual removal. Pruning runs on every
dashboard read; both controls live entirely in the browser (no server setting,
no telemetry). The server still shows only the current IST calendar month, so a
longer cache does not surface older headlines.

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

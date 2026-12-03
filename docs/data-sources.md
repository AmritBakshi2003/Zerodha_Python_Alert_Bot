# Data sources (C3 chart)

The chart shows market data without pretending it is something it is not. Every
source is fetched by the Python backend; the browser only talks to this
dashboard (`connect-src 'self'`). Chart candles never feed the bot engine or the
notifier. Opt-in labelled chart alerts go to a separate, display-only store (see
[ui-design.md](ui-design.md)); delayed, crypto and simulated sources are never
sent to an external channel.

## At a glance

| Picker label | Badge | Live? | Open interest | Needs an account? |
|---|---|---|---|---|
| NSE live (Upstox) | `LIVE` / `DELAYED` | Yes with a token; otherwise delayed fallback | Yes when the provider returns it | Optional Upstox token (read-only) |
| Delayed NSE (default) | `DELAYED` | No, unofficial and delayed | No | No |
| Forex (INR pairs) | `LIVE` / `DELAYED` | Free public spot rate, 24×5 | No | No |
| Crypto showcase | `SHOWCASE` | Forming candle, about 1–2 s | No | No |
| Demo replay | `DEMO` | No, synthetic | Yes (synthetic) | No |
| Kite live | `LIVE` / `SIMULATED` | Yes (real ticks) / Synthetic | Yes (NFO futures/options) | Yes (Zerodha account + data plan), or `--simulate-kite` |

`Kite live` becomes enabled when your Kite credentials and active daily access token exist, and the data-plan probe confirms market data is active on your plan. In testing mode (`--simulate-kite`), it uses synthetic in-memory ticks and displays a permanent purple `SIMULATED` badge. See [docs/live-feed.md](live-feed.md) for architecture and subscription limits.

## NSE live (Upstox, optional)

**What it is.** A read-only REST adapter for the NSE/BSE instruments the owner
already has access to. It is the `nse_live` chart source and only becomes `LIVE`
when `UPSTOX_ACCESS_TOKEN` (and optionally `UPSTOX_TOKEN_EXPIRY`) is set in
`.env`. Without a working token the picker still offers the source, but it
serves the **Delayed NSE** (Yahoo) candles and the payload is labelled
`nse_delayed` with the amber `DELAYED` badge. Live data is never claimed from a
missing, expired or rejected token.

**Endpoint.** `https://api.upstox.com/v2/historical-candle/intraday/<instrument>/<interval>`
with `Authorization: Bearer <token>`. The adapter is read-only by construction:
it calls only that candle endpoint and never places, modifies or cancels orders.
The token is stored in `.env`, never logged, and never sent to the browser.

**Intervals.** Upstox's intraday endpoint accepts `1minute` and `30minute`; the
dashboard requests `1minute` and resamples 3/5/15-minute candles locally, so the
timeframe selector behaves like the other sources.

**Instruments.** The default list covers the 14 NSE equities/indices plus four
NSE ETFs (`NIFTYBEES`, `BANKBEES`, `GOLDBEES`, `ITBEES`) and three MCX near-month
futures (`GOLD`, `SILVER`, `CRUDEOIL`). Upstox identifies instruments by
exchange + ISIN (for example `NSE_EQ|INE002A01030`) or an index key; the mapping
lives in `chart/symbols.py`. Re-verify those keys against Upstox's published
instrument dump before relying on a live token. An unknown symbol is refused with
a plain reason and falls back to the delayed source.

**Rate limits.** Upstox documents 10 requests/second per token. A thread-safe
token bucket gates every request; when it is empty the adapter returns a plain
"rate limited" message and the chart keeps the last good candles. Responses are
cached for 8 seconds through the same `ProviderCache` used by the other sources.

**Failure.** A 401/403 means the token was rejected; the message says to update
`UPSTOX_ACCESS_TOKEN`. A 429 or an empty bucket is reported as rate limited. In
every case the chart service falls back to Delayed NSE, so this source can never
block the dashboard.

## Forex (INR pairs)

**What it is.** The `forex` source offers `USDINR`, `EURINR`, `JPYINR` and
`GBPINR` (displayed as `USD / INR` and so on) without an account, key or Kite
dependency. It is a 24×5 market, so the NSE opening-range rule and open interest
never apply; the alert profile uses only EMA, RSI and MACD with `min_agree=2`.

**Provider.** A free public mid-market spot rate from
`https://wise.com/rates/live` is polled at most once every 10 seconds per pair.
Yahoo's public 1-minute candles (`USDINR=X`, `EURINR=X`, `JPYINR=X`, `GBPINR=X`)
are fetched once to seed the day's history. The provider is a mid-market
reference rate, not a tradable quote, and can differ from any broker's price.

**Candles from a rate buffer.** Each sample is appended to a small in-memory
buffer. Samples inside the same minute become one OHLC candle (first/last sample
as open/close, min/max as low/high); volume is zero. The 3/5/15-minute charts
resample that minute series locally. The buffer is process memory only, so a
restart re-seeds it from the public history.

**Honesty badge.** The badge is dynamic. It is `LIVE` only while a sample fetched
from the live provider is no more than 120 seconds old. Seeded history alone, a
closed weekend, a throttle skip or a provider failure shows `DELAYED` with the
last known prices. The same label is stamped on any opt-in labelled alert, so a
delayed rate can never be stored or rendered as `LIVE`.

**Failure.** If the live provider is down, a seeded buffer still serves candles
as `DELAYED`. With no history and no live sample the chart reports a plain
"temporarily unavailable" message and the rest of the dashboard keeps working.

## Delayed NSE

**Library.** [`yfinance`](https://pypi.org/project/yfinance/) 0.2.x, licensed
Apache-2.0, pinned as `yfinance>=0.2.54,<0.3` in both the `ui` and `dev` extras.
It is imported lazily by the adapter, so the headless bot never needs it.

**What it is.** Yahoo Finance's public NSE quotes. It is **unofficial**: Yahoo is
not an exchange feed, the data can be delayed, revised, missing, or blocked. The
page always says so with the amber `DELAYED` badge and a measured delay, not a
hardcoded "15 minutes".

**Mapping table.**

| `SYMBOLS` value | Provider ticker | Display label |
|---|---|---|
| `NSE:RELIANCE` | `RELIANCE.NS` | `RELIANCE` |
| Any other `NSE:<TICKER>` | `<TICKER>.NS` | `<TICKER>` |
| `NSE:NIFTY 50` (or `NSE:NIFTY`) | `^NSEI` | `NIFTY 50` |
| `NSE:BANK NIFTY` (or `NSE:BANKNIFTY`, `NSE:NIFTY BANK`) | `^NSEBANK` | `BANK NIFTY` |
| `NFO:*` | — | **Unsupported**: Yahoo has no free NFO futures/options mapping here |

**Default picker list** (used when `SYMBOLS` is empty): `NSE:RELIANCE`, `NSE:TCS`,
`NSE:INFY`, `NSE:HDFCBANK`, `NSE:ICICIBANK`, `NSE:SBIN`, `NSE:ITC`,
`NSE:BHARTIARTL`, `NSE:MARUTI`, `NSE:ASIANPAINT`, `NSE:BAJFINANCE`, `NSE:TITAN`,
`NSE:NIFTY 50`, `NSE:BANK NIFTY` — all verified against Yahoo.

NFO is refused with a plain-language reason rather than silently remapped. The
OI panel is hidden because this source has no open interest; the page says "No
OI data from this source".

**Limits.** Yahoo caps history per interval: 1-minute data goes back about five
trading days (the adapter requests `5d`), while 5- and 15-minute data use `1mo`.
The chart asks for at most 5000 candles (roughly 13 years of daily bars). A 3-minute
timeframe is always resampled from 1-minute candles so it matches the 1-minute
series; daily, weekly and monthly bars are native Yahoo intervals; longer zoom
levels (7 days, 30 days, 1 year, 5 year, 10 year, lifetime) use the longest
supported period. The adapter never requests a date range that the provider does
not support; the latest session is what the page shows.

**Freshness.** For every payload the backend compares the last candle's true UTC
epoch with the current clock and reports `age_seconds`, `N min old`, and the
measured `delay_seconds`. The UI displays "Latest candle HH:MM IST, N min old"
and "Last checked HH:MM:SS". Outside NSE hours the page says the market is closed
instead of calling old data an error.

**Rate limits and failure.** A 5–10 second server-side cache (8 s default) is
shared through `ProviderCache`: one fetch at a time per symbol/interval
(coalescing with a lock), exponential backoff with jitter, and a circuit breaker
after 3 consecutive failures for 60 seconds. On failure the last good candles
stay visible with "Stale since HH:MM:SS", and the next retry is automatic. Error
messages are generic and never include a provider URL or response body.

## Crypto showcase

**Provider.** [Binance's public klines endpoint](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints):
`https://api.binance.com/api/v3/klines` (public market data; no API key, no
account, no secret). The adapter sends only fixed allowlisted parameters
(`symbol`, `interval`, `limit`) to that fixed host; a user-supplied URL is
impossible. The dashboard's short cache (1.5 s) and its 2-second live poll stay
well below Binance's ~6000 request-weight/minute budget (a klines call weighs 2).

**Pairs** (all mapped from the advertised universe):
`BTC -> BTCUSDT`, `ETH -> ETHUSDT`, `SOL -> SOLUSDT`, `XRP -> XRPUSDT`,
`ADA -> ADAUSDT`, `DOGE -> DOGEUSDT`, `LINK -> LINKUSDT`, `AVAX -> AVAXUSDT`,
`DOT -> DOTUSDT`, `BCH -> BCHUSDT`, `LTC -> LTCUSDT`, `UNI -> UNIUSDT`,
`ATOM -> ATOMUSDT`. The internal pair label (`BTC/USDT`) is converted to the
concatenated Binance symbol (`BTCUSDT`) only at the fetch call.

**Timeframes.** 1, 5 and 15 minute are native; 3 minute is resampled from 1 minute;
1 day, 1 week and 1 month are native provider intervals; longer zoom levels
(7 days … lifetime) use the provider's longest lookback.
Binance klines return up to 100 requested candles with an `openTime` in
milliseconds, which the adapter divides by 1000 to get the UTC epoch seconds
every other source uses. The forming candle is polled by the backend and pushed
to the page every 2 seconds (the page calls `/api/chart/live`; no provider URL
reaches the browser).

**Honesty.** The badge is blue `SHOWCASE`, never the NSE badge, and the copy says
"Crypto showcase is not NSE data." ORB is marked unavailable because it is an NSE
session rule; OI says "No OI data from this source".

**Failure.** If Binance is unreachable, rate-limits (HTTP 429) or temporarily
bans the IP (HTTP 418), the same cache/backoff/stale path applies. A failure here
must never block Delayed NSE or the Demo.

## Demo replay

`DemoSource` builds the same synthetic day as `kite-alerts demo` with
`kite_alerts.demo.synthetic_day`, labels it `DEMO`, and computes chart indicators
from that frame. It has one symbol, `DEMO:FUT`, and synthetic OI, so the OI panel
can be demonstrated. Nothing is persisted and no alert is produced; the demo page
and the CLI remain the replay path that runs the real engine.

## Kite live

**Service.** `LiveFeedService` under `src/kite_alerts/ui/live_feed.py`. Streams real-time ticks into 1-minute forming candles using `CandleBuilder`, resamples higher timeframes (such as 3m), and pushes throttled events to browser clients over Server-Sent Events (`/api/chart/stream`).

**Honest Badges.** Green `LIVE` appears strictly when real ticks are arriving within a 30-second window during open market hours. Outside market hours, `"Market closed"` is displayed; when delayed or disconnected, amber `"Stale since HH:MM:SS"` or `"LIVE: waiting for ticks"` is shown.

**Simulator.** Started with `kite-alerts ui --simulate-kite`. Renders a permanent purple `SIMULATED` badge and exercises the entire pipeline (equity, futures OI, disconnects, token expiry) offline without Zerodha credentials.

For details, limits, and the Twisted reactor singleton design, see [docs/live-feed.md](live-feed.md).

## Provider terms and rate limits

These are the terms a user is actually accepting by opening the dashboard; the
badges and the local-only design are not a licence.

| Provider | Used for | Terms / documentation | Published limits |
|---|---|---|---|
| Yahoo Finance (via `yfinance`) | Delayed NSE | [Yahoo Terms of Service](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html); [`yfinance`](https://pypi.org/project/yfinance/) is an independent Apache-2.0 library, not a Yahoo product | No documented API, SLA or rate limit for this endpoint. The adapter self-limits: one fetch at a time per symbol/interval, 8 s cache, exponential backoff, 60 s circuit breaker |
| Binance | Crypto showcase | [Binance public klines docs](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints); [Binance terms](https://www.binance.com/en/terms) | Public market data, no key. Published budget is ~6000 request weight/minute per IP; a klines call weighs 2. The dashboard caches for 1.5 s and polls every 2 s |

**Honesty note for Yahoo.** The delayed-NSE path uses the public chart endpoint
behind Yahoo Finance pages. Yahoo does not document or support it as an API for
third-party applications, publishes no SLA, and its terms above are the ones
that apply — the operator must decide whether that use is acceptable in their
jurisdiction. This project never redistributes the data, never sends it to the
notifier or the alert store, and labels every response `DELAYED`. If Yahoo's
terms are not acceptable, use Kite live (your own data plan) or Demo replay.

**Verifying a provider today.** Run the manual smoke script on a networked
machine; it calls the same allowlisted adapters and fails loudly if the payload
shape changed:

```bash
py -3 scripts/smoke_sources.py
py -3 scripts/smoke_sources.py --provider binance --interval 5
```

It prints candle count, last-candle UTC time and the measured lag, and exits
non-zero on failure. It is deliberately not in CI (no network) and its results
are UNVERIFIED until a human runs it.



Every adapter implements the small `ChartSource` protocol in
`src/kite_alerts/ui/chart/sources.py`:

```python
class ChartSource(Protocol):
    id: str  # stable picker id, e.g. "nse_delayed"
    label: str  # human label
    badge: str  # DELAYED / SHOWCASE / DEMO / LIVE
    supports_oi: bool
    enabled: bool  # False keeps it visible but disabled
    session_based: bool  # False: do not pretend an NSE ORB applies

    def symbols(self, settings: Settings | None) -> tuple[SymbolInfo, ...]: ...
    def fetch(self, symbol: str, interval: int, settings: Settings | None) -> SourceSeries: ...
```

`fetch` returns normalised `Candle` objects with a true UTC epoch `time` and at
most one `SourceSeries`; it must:

1. accept only allowlisted symbols and intervals (never a URL);
2. raise `SourceError` with a plain message and optional `retry_after`, never a
   provider exception, URL or raw body;
3. go through a `ProviderCache` for caching/backoff;
4. avoid importing the alert engine, notifier or store.

Register it in `default_sources()` and in the picker metadata
(`/api/data-sources`); add it to `docs/data-sources.md` and tests with a fake
fetcher. `ChartService` turns `SourceError` into a 422/503 JSON response and
builds indicators, signal meter, freshness and watchlist rows for every source.

## Watchlist

The watchlist is **user-curated**: it lists only the symbols the owner added, so
no chart is downloaded until it is asked for. Add or remove the currently
charted symbol from the **Add to Watchlist** / **Remove from Watchlist** button
beside **Enable alerts for this chart** in the Latest alerts panel, or type an
`NSE:` symbol in the Watchlist panel. Entries are stored per source in
`data/chart_watchlist.json` (git-ignored), atomically, not in `localStorage`.
Each source keeps its own list: a chart added under NSE live (Upstox) is not
shown under Delayed NSE, even though both can serve the same candles. The NSE
sources accept any safe NSE symbol; other sources accept a symbol from their
advertised universe.
The Demo replay saves nothing; its single synthetic row is always shown. The browser
separately remembers the last source, symbol, timeframe, chart type and
indicator toggles in `localStorage`; no secret is stored there. Rows show the
last price, change %, a small sparkline, freshness, and are cached for 15 seconds
plus the provider cache.

## Kite live (implemented)

Live Kite data needs the user's **own** Kite Connect app and a market-data plan
(bring-your-own-key). The Connect page handles the login and data-plan probe;
`LiveFeedService` opens the `KiteTicker` websocket and streams forming candles
to the chart. The feed is for visualisation only — it never reaches the alert
engine, the notifier or the alert store.

## Security and alert isolation

- Loopback only, Host-header validation, strict CSP (`connect-src 'self'`), no
  CORS, same-origin checks on watchlist writes.
- Source, symbol, interval and limit are validated against allowlists/regex; the
  backend only contacts fixed provider hosts (SSRF tests prove a URL in a symbol
  field never causes a request).
- Provider errors are not logged with URLs or bodies; logs contain only a concise
  event and exception class.
- No chart code path imports or calls the engine, notifier, alert store or
  history. Tests assert the alert store is untouched and every chart route keeps
  working with alert sending forbidden.

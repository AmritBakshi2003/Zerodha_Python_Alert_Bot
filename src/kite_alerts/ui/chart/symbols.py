"""Symbol mapping for the free sources.

The delayed NSE source is Yahoo Finance, which uses ``.NS`` tickers and its own
index symbols. NFO futures/options have no free delayed equivalent here, so they
are shown as unsupported instead of being silently remapped.
"""

from __future__ import annotations

import calendar
import csv
import functools
import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from .types import SymbolInfo

#: Bundled full NSE master (symbol, name, ISIN, series). Generated offline by
#: scripts/refresh_symbols.py from the free public NSE CSV — no runtime network.
NSE_MASTER_PATH = Path(__file__).resolve().parents[4] / "config" / "nse_symbols.csv"


@functools.lru_cache(maxsize=1)
def load_nse_master() -> tuple[dict[str, str], ...]:
    """Return the bundled NSE symbol master; empty when not installed/bundled."""
    try:
        with NSE_MASTER_PATH.open(encoding="utf-8", newline="") as handle:
            return tuple(
                {
                    "symbol": str(row.get("symbol") or "").strip().upper(),
                    "name": " ".join(str(row.get("name") or "").split()),
                    "isin": str(row.get("isin") or "").strip().upper(),
                    "series": str(row.get("series") or "").strip().upper(),
                }
                for row in csv.DictReader(handle)
                if str(row.get("symbol") or "").strip()
                and str(row.get("isin") or "").startswith("INE")
            )
    except (OSError, csv.Error):
        return ()


@functools.lru_cache(maxsize=1)
def _master_by_symbol() -> dict[str, dict[str, str]]:
    return {row["symbol"]: row for row in load_nse_master()}


def all_nse_symbols() -> tuple[SymbolInfo, ...]:
    """Every listed NSE company plus the supported indices (chart picker only)."""
    seen: set[str] = set()
    result: list[SymbolInfo] = []
    for row in load_nse_master():
        symbol = row["symbol"]
        if symbol in seen:
            continue
        seen.add(symbol)
        result.append(SymbolInfo(f"NSE:{symbol}", row["name"] or symbol, f"{symbol}.NS"))
    for symbol, (provider, label) in NSE_INDEX_MAP.items():
        if symbol in seen:
            continue
        seen.add(symbol)
        result.append(SymbolInfo(symbol, label, provider))
    return tuple(result)


def all_upstox_symbols(reference: date | None = None) -> tuple[SymbolInfo, ...]:
    """Every listed NSE company with its Upstox key, plus indices/ETFs/MCX."""
    seen: set[str] = set()
    result: list[SymbolInfo] = []
    for info in all_nse_symbols():
        mapped = resolve_upstox_symbol(info.symbol, reference)
        if mapped.symbol in seen:
            continue
        seen.add(mapped.symbol)
        result.append(mapped)
    for extra in (*UPSTOX_ETF_SYMBOLS, *MCX_INSTRUMENTS):
        mapped = resolve_upstox_symbol(extra, reference)
        if mapped.symbol in seen:
            continue
        seen.add(mapped.symbol)
        result.append(mapped)
    return tuple(result)


NSE_INDEX_MAP: dict[str, tuple[str, str]] = {
    "NSE:NIFTY 50": ("^NSEI", "NIFTY 50"),
    "NSE:NIFTY": ("^NSEI", "NIFTY 50"),
    "NSE:BANK NIFTY": ("^NSEBANK", "BANK NIFTY"),
    "NSE:BANKNIFTY": ("^NSEBANK", "BANK NIFTY"),
    "NSE:NIFTY BANK": ("^NSEBANK", "BANK NIFTY"),
}

DEFAULT_NSE_SYMBOLS: tuple[str, ...] = (
    "NSE:RELIANCE",
    "NSE:TCS",
    "NSE:INFY",
    "NSE:HDFCBANK",
    "NSE:ICICIBANK",
    "NSE:SBIN",
    "NSE:ITC",
    "NSE:BHARTIARTL",
    "NSE:MARUTI",
    "NSE:ASIANPAINT",
    "NSE:BAJFINANCE",
    "NSE:TITAN",
    "NSE:NIFTY 50",
    "NSE:BANK NIFTY",
)

#: Forex pairs that are quoted against the rupee. Internal labels avoid ``/``
#: because the chart routes accept only safe symbol characters; the provider
#: ticker keeps the Yahoo ``=X`` suffix and Wise gets the ISO codes at fetch time.
FOREX_SYMBOLS: tuple[SymbolInfo, ...] = (
    SymbolInfo("USDINR", "USD / INR", "USDINR=X"),
    SymbolInfo("EURINR", "EUR / INR", "EURINR=X"),
    SymbolInfo("JPYINR", "JPY / INR", "JPYINR=X"),
    SymbolInfo("GBPINR", "GBP / INR", "GBPINR=X"),
)

CRYPTO_SYMBOLS: tuple[SymbolInfo, ...] = (
    SymbolInfo("BTC", "BTC / USD", "BTCUSDT"),
    SymbolInfo("ETH", "ETH / USD", "ETHUSDT"),
    SymbolInfo("SOL", "SOL / USD", "SOLUSDT"),
    SymbolInfo("XRP", "XRP / USD", "XRPUSDT"),
    SymbolInfo("ADA", "ADA / USD", "ADAUSDT"),
    SymbolInfo("DOGE", "DOGE / USD", "DOGEUSDT"),
    SymbolInfo("LINK", "LINK / USD", "LINKUSDT"),
    SymbolInfo("AVAX", "AVAX / USD", "AVAXUSDT"),
    SymbolInfo("DOT", "DOT / USD", "DOTUSDT"),
    SymbolInfo("BCH", "BCH / USD", "BCHUSDT"),
    SymbolInfo("LTC", "LTC / USD", "LTCUSDT"),
    SymbolInfo("UNI", "UNI / USD", "UNIUSDT"),
    SymbolInfo("ATOM", "ATOM / USD", "ATOMUSDT"),
)

DEMO_SYMBOL = SymbolInfo("DEMO:FUT", "DEMO:FUT", "DEMO:FUT")

#: Upstox instrument keys for the default NSE universe and the four ETFs.
#:
#: Upstox identifies an instrument by exchange + ISIN (``NSE_EQ|INE...``) or by
#: index key. These keys are configuration, not market data: re-verify them
#: against Upstox's published instrument dump before relying on a live token.
#: A symbol with no key here is shown as unsupported and falls back to Yahoo.
UPSTOX_INSTRUMENTS: dict[str, str] = {
    "NSE:RELIANCE": "NSE_EQ|INE002A01030",
    "NSE:TCS": "NSE_EQ|INE467B30140",
    "NSE:INFY": "NSE_EQ|INE009A01021",
    "NSE:HDFCBANK": "NSE_EQ|INE040A01034",
    "NSE:ICICIBANK": "NSE_EQ|INE090A01021",
    "NSE:SBIN": "NSE_EQ|INE062A01020",
    "NSE:ITC": "NSE_EQ|INE154A01025",
    "NSE:BHARTIARTL": "NSE_EQ|INE397D01024",
    "NSE:MARUTI": "NSE_EQ|INE585B01010",
    "NSE:ASIANPAINT": "NSE_EQ|INE021A01026",
    "NSE:BAJFINANCE": "NSE_EQ|INE296A01024",
    "NSE:TITAN": "NSE_EQ|INE280A01028",
    "NSE:NIFTY 50": "NSE_INDEX|NIFTY_50",
    "NSE:BANK NIFTY": "NSE_INDEX|NIFTY_BANK",
    "NSE:NIFTYBEES": "NSE_EQ|INE008A01028",
    "NSE:BANKBEES": "NSE_EQ|INE008A01036",
    "NSE:GOLDBEES": "NSE_EQ|INE008A01044",
    "NSE:ITBEES": "NSE_EQ|INE008A01052",
}

#: NSE-listed ETFs offered in the live watchlist (same exchange infrastructure).
UPSTOX_ETF_SYMBOLS: tuple[str, ...] = (
    "NSE:NIFTYBEES",
    "NSE:BANKBEES",
    "NSE:GOLDBEES",
    "NSE:ITBEES",
)

#: MCX base names. The active monthly contract is computed from the date.
MCX_INSTRUMENTS: dict[str, str] = {
    "GOLD": "GOLD",
    "SILVER": "SILVER",
    "CRUDEOIL": "CRUDEOIL",
}


def active_mcx_month(reference: date) -> tuple[int, int]:
    """Return the (year, month) of the front MCX monthly contract.

    MCX near-month contracts roll before the month ends, so the tradeable
    monthly future in November is the December contract.
    """
    year = reference.year + (1 if reference.month == 12 else 0)
    month = 1 if reference.month == 12 else reference.month + 1
    return year, month


def upstox_mcx_key(base: str, reference: date | None = None) -> str:
    """Build the Upstox instrument key for an MCX monthly future.

    Example: ``upstox_mcx_key("GOLD", date(2026, 11, 30))`` returns
    ``MCX_FO|GOLD26DECFUT`` (the December 2026 contract).
    """
    day = reference or date.today()
    year, month = active_mcx_month(day)
    code = f"{str(year)[2:]}{calendar.month_abbr[month].upper()}"
    return f"MCX_FO|{str(base).strip().upper()}{code}FUT"


def _upstox_mcx_name(raw: str) -> str | None:
    symbol = str(raw).strip().upper()
    if symbol.startswith("MCX:"):
        symbol = symbol.split(":", 1)[1]
    return symbol if symbol in MCX_INSTRUMENTS else None


def resolve_upstox_symbol(raw: str, reference: date | None = None) -> SymbolInfo:
    """Map one symbol to an Upstox instrument key, or explain why it cannot be."""
    symbol = " ".join(str(raw).strip().upper().split())
    key = UPSTOX_INSTRUMENTS.get(symbol)
    if key is not None:
        label = symbol.split(":", 1)[1] if ":" in symbol else symbol
        return SymbolInfo(symbol, label, key)
    # Any listed NSE equity has an ISIN in the bundled master; Upstox keys
    # equities as NSE_EQ|<ISIN>. This makes the whole universe live-capable
    # when an Upstox token is configured.
    if symbol.startswith("NSE:"):
        row = _master_by_symbol().get(symbol.split(":", 1)[1])
        if row is not None:
            return SymbolInfo(symbol, row["name"] or row["symbol"], f"NSE_EQ|{row['isin']}")
    mcx = _upstox_mcx_name(symbol)
    if mcx is not None:
        return SymbolInfo(mcx, mcx, upstox_mcx_key(mcx, reference))
    return SymbolInfo(
        symbol,
        symbol,
        "",
        supported=False,
        reason=(
            "No Upstox instrument key is configured for this symbol. Delayed NSE "
            "covers the default NSE equities, indices and ETFs."
        ),
    )


def upstox_symbols(
    configured: Iterable[str], reference: date | None = None
) -> tuple[SymbolInfo, ...]:
    """Configured symbols plus the ETF/MCX list, preserving order and deduping."""
    seen: set[str] = set()
    result: list[SymbolInfo] = []
    source = list(configured) or list(DEFAULT_NSE_SYMBOLS)
    source.extend(UPSTOX_ETF_SYMBOLS)
    source.extend(MCX_INSTRUMENTS)
    for raw in source:
        info = resolve_upstox_symbol(raw, reference)
        if info.symbol in seen:
            continue
        seen.add(info.symbol)
        result.append(info)
    return tuple(result)


_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9&._-]{0,39}$")
_SYMBOL_RE = re.compile(r"^(?:[A-Z0-9]{2,8}:[A-Z0-9][A-Z0-9&._ -]{0,39}|[A-Z0-9]{2,10})$")


def resolve_nse_symbol(raw: str) -> SymbolInfo:
    """Map one configured symbol to a Yahoo ticker, or explain why it cannot be."""
    symbol = " ".join(str(raw).strip().upper().split())
    if symbol in NSE_INDEX_MAP:
        provider, label = NSE_INDEX_MAP[symbol]
        return SymbolInfo(symbol, label, provider)
    if symbol.startswith("NFO:"):
        return SymbolInfo(
            symbol,
            symbol,
            "",
            supported=False,
            reason=(
                "NFO futures and options are not available from the delayed NSE "
                "source. Choose an NSE equity or index, or use Kite live later."
            ),
        )
    if not symbol.startswith("NSE:"):
        return SymbolInfo(
            symbol,
            symbol,
            "",
            supported=False,
            reason=(
                "The delayed NSE source only maps NSE equities (NSE:RELIANCE) and the "
                "NIFTY 50 / BANK NIFTY indices."
            ),
        )
    ticker = symbol.split(":", 1)[1]
    row = _master_by_symbol().get(ticker)
    if row is not None:
        return SymbolInfo(symbol, row["name"] or ticker, f"{ticker}.NS")
    if not _TICKER_RE.match(ticker):
        return SymbolInfo(
            symbol,
            symbol,
            "",
            supported=False,
            reason="That NSE ticker contains characters the delayed source cannot map.",
        )
    # Not in the bundled master: refuse rather than guess. Run
    # scripts/refresh_symbols.py to pick up fresh listings.
    return SymbolInfo(
        symbol,
        symbol,
        "",
        supported=False,
        reason="Not in the bundled NSE list. Run scripts/refresh_symbols.py to refresh it.",
    )


def delayed_symbols(configured: Iterable[str]) -> tuple[SymbolInfo, ...]:
    """Configured symbols plus safe defaults, preserving order and dropping duplicates."""
    seen: set[str] = set()
    result: list[SymbolInfo] = []
    source = list(configured) or list(DEFAULT_NSE_SYMBOLS)
    for raw in source:
        info = resolve_nse_symbol(raw)
        if info.symbol in seen:
            continue
        seen.add(info.symbol)
        result.append(info)
    return tuple(result)


def crypto_symbols() -> tuple[SymbolInfo, ...]:
    return CRYPTO_SYMBOLS


def forex_symbols() -> tuple[SymbolInfo, ...]:
    """The four INR pairs offered by the ``forex`` chart source."""
    return FOREX_SYMBOLS


def resolve_forex_symbol(raw: str) -> SymbolInfo:
    """Map one internal pair label (``USDINR``) to a Yahoo ticker, or explain why."""
    symbol = " ".join(str(raw).strip().upper().replace("/", "").replace("-", "").split())
    for info in FOREX_SYMBOLS:
        if info.symbol == symbol:
            return info
    return SymbolInfo(
        symbol or str(raw).strip().upper(),
        symbol or str(raw).strip().upper(),
        "",
        supported=False,
        reason=("The forex source supports USD/INR, EUR/INR, JPY/INR and GBP/INR only."),
    )


def is_safe_symbol(symbol: str) -> bool:
    return bool(_SYMBOL_RE.match(str(symbol).strip().upper()))


def lookup_nse(configured: Iterable[str], symbol: str) -> SymbolInfo:
    normalized = " ".join(str(symbol).strip().upper().split())
    # Explicitly configured symbols are trusted even when they are not in the
    # bundled master (custom tickers, test fixtures).
    for raw in configured:
        candidate = " ".join(str(raw).strip().upper().split())
        if candidate == normalized and normalized.startswith("NSE:"):
            ticker = normalized.split(":", 1)[1]
            if _TICKER_RE.match(ticker):
                return SymbolInfo(normalized, ticker, f"{ticker}.NS")
    for info in delayed_symbols(configured):
        if info.symbol == normalized:
            return info
    return resolve_nse_symbol(normalized)

"""Refresh the bundled NSE symbol master from the free public NSE CSV.

NSE blocks plain scripted downloads, so this script warms a session on the main
site first (the same approach used by scripts/refresh_holidays.py). It writes
config/nse_symbols.csv with symbol, company name, ISIN and series for every
listed company. Run it periodically; the app never fetches this at runtime.

Usage: py -3 scripts/refresh_symbols.py
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import requests

MASTER_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
SITE_URL = "https://www.nseindia.com/"
OUTPUT = Path(__file__).resolve().parents[1] / "config" / "nse_symbols.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": SITE_URL,
}


def fetch_master() -> str:
    """Fetch the CSV with a warmed session; return its text."""
    session = requests.Session()
    session.get(SITE_URL, headers=HEADERS, timeout=15)
    response = session.get(MASTER_URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.text


def parse_rows(text: str) -> list[dict[str, str]]:
    """Parse the CSV into clean rows with a valid symbol and ISIN."""
    rows: list[dict[str, str]] = []
    reader = csv.DictReader(io.StringIO(text))
    # NSE's header has leading spaces (e.g. " SERIES"); normalise the keys.
    reader.fieldnames = [name.strip() for name in (reader.fieldnames or [])]
    for raw in reader:
        symbol = (raw.get("SYMBOL") or "").strip().upper()
        name = " ".join((raw.get("NAME OF COMPANY") or "").split())
        isin = (raw.get("ISIN NUMBER") or "").strip().upper()
        series = (raw.get("SERIES") or "").strip().upper()
        if not symbol or not isin or not isin.startswith("INE"):
            continue
        rows.append({"symbol": symbol, "name": name, "isin": isin, "series": series})
    # Stable order, one row per symbol.
    rows.sort(key=lambda row: row["symbol"])
    unique: dict[str, dict[str, str]] = {}
    for row in rows:
        unique.setdefault(row["symbol"], row)
    return list(unique.values())


def main() -> None:
    text = fetch_master()
    rows = parse_rows(text)
    if not rows:
        raise SystemExit("NSE master returned no usable rows; keeping the existing file.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["symbol", "name", "isin", "series"], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} NSE symbols to {OUTPUT}")


if __name__ == "__main__":
    main()

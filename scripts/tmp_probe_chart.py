from __future__ import annotations

import urllib.error
import urllib.request

BASE = "https://zerodha-python-alert-bot.vercel.app"


def probe(path: str) -> None:
    req = urllib.request.Request(BASE + path, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            status, headers, body = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        status, headers, body = e.code, e.headers, e.read()
    print(
        f"{path} -> {status} x-vercel-error={headers.get('x-vercel-error')} "
        f"body={body[:220].decode('utf-8', 'replace')}"
    )


for path in (
    "/api/chart/symbols?source=nse_delayed",
    "/api/chart/symbols?source=crypto_showcase",
    "/api/chart/candles?source=nse_delayed&symbol=NSE:RELIANCE&interval=5&limit=300",
    "/api/chart/candles?source=crypto_showcase&symbol=BTC&interval=5&limit=300",
    "/api/data-sources",
):
    probe(path)

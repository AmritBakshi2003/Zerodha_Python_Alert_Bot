"""The fetch allowlist must cover the whole advertised crypto symbol universe.

`CRYPTO_SYMBOLS` advertises 13 pairs, but the old Kraken allowlist only allowed
BTC/ETH, so the other rows appeared in the watchlist with no candles and no
chart. The source now uses Binance klines and keeps the allowlist derived from
the advertised universe so the two can never drift apart.
"""

from __future__ import annotations

from kite_alerts.ui.chart.resilience import ProviderCache
from kite_alerts.ui.chart.sources import (
    BINANCE_PAIRS,
    CryptoShowcaseSource,
    to_binance_symbol,
)
from kite_alerts.ui.chart.symbols import CRYPTO_SYMBOLS


def _rows() -> list[list[object]]:
    base_ms = 1_796_000_000 * 1000
    return [
        [
            base_ms + i * 300 * 1000,
            "100",
            "101",
            "99",
            "100",
            "10",
            base_ms + i * 300 * 1000 + 299_999,
        ]
        for i in range(20)
    ]


class _Response:
    status_code = 200

    def json(self) -> list[list[object]]:
        return _rows()


def test_fetch_allowlist_matches_the_symbol_universe() -> None:
    expected = {info.symbol: info.provider_symbol for info in CRYPTO_SYMBOLS}
    assert len(expected) >= 10
    assert expected == BINANCE_PAIRS


def test_all_pairs_convert_to_a_binance_symbol() -> None:
    for info in CRYPTO_SYMBOLS:
        assert to_binance_symbol(info.provider_symbol) == info.provider_symbol
        assert "/" not in info.provider_symbol


def test_non_btc_eth_pairs_return_candles() -> None:
    for info in CRYPTO_SYMBOLS:
        source = CryptoShowcaseSource(
            http_get=lambda *_, **__: _Response(),
            cache=ProviderCache(ttl=0),
        )
        result = source.fetch(info.symbol, 5, None)
        assert result.candles, info.symbol

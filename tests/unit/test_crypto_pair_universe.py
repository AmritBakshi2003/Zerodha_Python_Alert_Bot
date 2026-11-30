"""The fetch allowlist must cover the whole advertised crypto symbol universe.

`CRYPTO_SYMBOLS` advertises 13 pairs, but `KRAKEN_PAIRS` only allowed BTC/ETH,
so the other rows appeared in the watchlist with no candles and no chart.
"""

from __future__ import annotations

from kite_alerts.ui.chart.resilience import ProviderCache
from kite_alerts.ui.chart.sources import KRAKEN_PAIRS, CryptoShowcaseSource
from kite_alerts.ui.chart.symbols import CRYPTO_SYMBOLS


class _Response:
    status_code = 200

    def __init__(self, pair: str) -> None:
        self._pair = pair

    def json(self) -> dict[str, object]:
        return {
            "error": [],
            "result": {
                self._pair: [
                    [1_796_000_000 + i * 300, "100", "101", "99", "100", "10", 1, i]
                    for i in range(20)
                ]
            },
        }


def test_fetch_allowlist_matches_the_symbol_universe() -> None:
    expected = {info.symbol: info.provider_symbol for info in CRYPTO_SYMBOLS}
    assert len(expected) >= 10
    assert expected == KRAKEN_PAIRS


def test_non_btc_eth_pairs_return_candles() -> None:
    for info in CRYPTO_SYMBOLS:
        source = CryptoShowcaseSource(
            http_get=lambda *_, _pair=info.provider_symbol, **__: _Response(_pair),
            cache=ProviderCache(ttl=0),
        )
        result = source.fetch(info.symbol, 5, None)
        assert result.candles, info.symbol

from __future__ import annotations

from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context
from kite_alerts.ui.chart.symbols import CRYPTO_SYMBOLS, DEFAULT_NSE_SYMBOLS


class TestSymbolUniverse:
    def test_crypto_showcase_offers_many_verified_pairs(self) -> None:
        ids = {info.symbol for info in CRYPTO_SYMBOLS}
        assert len(ids) >= 10, ids
        assert {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LINK", "AVAX", "DOT"} <= ids
        assert all(info.provider_symbol and info.supported for info in CRYPTO_SYMBOLS)

    def test_delayed_nse_offers_many_equities_and_indices(self) -> None:
        assert len(DEFAULT_NSE_SYMBOLS) >= 8, DEFAULT_NSE_SYMBOLS
        for symbol in ("NSE:TCS", "NSE:INFY", "NSE:HDFCBANK", "NSE:SBIN"):
            assert symbol in DEFAULT_NSE_SYMBOLS
        assert "NSE:NIFTY 50" in DEFAULT_NSE_SYMBOLS
        assert "NSE:BANK NIFTY" in DEFAULT_NSE_SYMBOLS

    def test_alert_worker_covers_the_whole_universe_at_a_sane_poll_rate(self, tmp_path) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        assert len(context._source_symbols("crypto_showcase")) >= 10
        assert len(context._source_symbols("nse_delayed")) >= 8
        assert SourceAlertWorker.__dataclass_fields__["interval_seconds"].default >= 30

"""Full NSE symbol universe: bundled master drives charts, alerts stay scoped."""

from __future__ import annotations

from pathlib import Path

import kite_alerts
from kite_alerts.ui.chart.sources import DelayedNSESource
from kite_alerts.ui.chart.symbols import (
    all_nse_symbols,
    delayed_symbols,
    load_nse_master,
    resolve_nse_symbol,
    resolve_upstox_symbol,
)
from kite_alerts.ui.chart.upstox_source import UpstoxSource

ROOT = kite_alerts.__path__[0]


class TestNseMaster:
    def test_master_contains_full_listed_universe(self) -> None:
        master = load_nse_master()
        assert len(master) > 2000
        assert all(row["isin"].startswith("INE") for row in master)

    def test_all_nse_symbols_covers_master(self) -> None:
        assert len(all_nse_symbols()) > 2000

    def test_resolve_nse_symbol_uses_master(self) -> None:
        info = resolve_nse_symbol("NSE:RELIANCE")
        assert info.supported
        assert info.provider_symbol == "RELIANCE.NS"

    def test_resolve_upstox_symbol_derives_isin_key(self) -> None:
        info = resolve_upstox_symbol("NSE:RELIANCE")
        assert info.supported
        assert info.provider_symbol == "NSE_EQ|INE002A01030"

    def test_unsafe_symbol_is_unsupported(self) -> None:
        info = resolve_nse_symbol("NSE:BAD!SYMBOL")
        assert not info.supported

    def test_custom_ticker_still_maps_to_yahoo(self) -> None:
        info = resolve_nse_symbol("NSE:TEST")
        assert info.supported
        assert info.provider_symbol == "TEST.NS"


class TestChartSourcesShowFullUniverse:
    def test_delayed_source_lists_all_companies(self) -> None:
        symbols = DelayedNSESource().symbols(None)
        assert len(symbols) > 2000

    def test_upstox_source_lists_all_companies(self) -> None:
        symbols = UpstoxSource().symbols(None)
        assert len(symbols) > 2000

    def test_alert_defaults_stay_scoped(self) -> None:
        """The default alert universe must NOT expand with the chart list."""
        assert len(delayed_symbols(())) < 40


class TestSearchablePicker:
    def test_search_field_exists(self) -> None:
        html = (Path(kite_alerts.__file__).parent / "ui" / "static" / "index.html").read_text(
            encoding="utf-8"
        )
        assert 'id="chart-symbol-search"' in html

    def test_js_filters_full_list(self) -> None:
        js = (Path(kite_alerts.__file__).parent / "ui" / "static" / "chart.js").read_text(
            encoding="utf-8"
        )
        assert "function renderSymbolOptions" in js
        assert "provider_symbol" in js

    def test_typeahead_suggestion_box_exists(self) -> None:
        html = (Path(kite_alerts.__file__).parent / "ui" / "static" / "index.html").read_text(
            encoding="utf-8"
        )
        assert 'id="chart-symbol-suggestions"' in html
        assert 'class="symbol-suggestions"' in html

    def test_typeahead_js_and_keyboard_nav(self) -> None:
        js = (Path(kite_alerts.__file__).parent / "ui" / "static" / "chart.js").read_text(
            encoding="utf-8"
        )
        assert "function renderSuggestions" in js
        assert "function chooseSuggestion" in js
        assert 'event.key === "ArrowDown"' in js
        assert 'event.key === "Enter"' in js

    def test_typeahead_css_exists(self) -> None:
        css = (Path(kite_alerts.__file__).parent / "ui" / "static" / "styles.css").read_text(
            encoding="utf-8"
        )
        assert ".symbol-suggestions" in css
        assert ".symbol-suggestion" in css

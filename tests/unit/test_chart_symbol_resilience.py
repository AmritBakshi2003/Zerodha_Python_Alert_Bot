"""The chart symbol picker must survive a transient provider/API failure."""

from __future__ import annotations

from pathlib import Path

import kite_alerts

CHART_JS = Path(kite_alerts.__file__).parent / "ui" / "static" / "chart.js"


class TestSymbolPickerResilience:
    def test_symbols_are_cleared_only_after_a_successful_fetch(self) -> None:
        js = CHART_JS.read_text(encoding="utf-8")
        function = js.split("async function loadSymbols()", 1)[1].split("/* ---", 1)[0]
        fetch_at = function.index('api("/api/chart/symbols')
        clear_at = function.index("clear(select)")
        assert clear_at > fetch_at, "the picker is emptied before the fetch can fail"

    def test_failed_symbol_fetch_retries_with_a_bounded_counter(self) -> None:
        js = CHART_JS.read_text(encoding="utf-8")
        function = js.split("async function loadSymbols()", 1)[1].split("/* ---", 1)[0]
        assert "symbolRetries" in function
        assert "setTimeout" in function
        assert "keeping the last symbol list" in function

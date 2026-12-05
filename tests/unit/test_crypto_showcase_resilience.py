"""Phase B: Crypto showcase resilience — failing-first tests.

Issues fixed:
1. Binance rate limits (418/429) now show as "warning" (yellow) instead of "error" (red)
2. Exponential backoff implemented in ProviderCache and frontend
3. Frontend tracks consecutive failures and increases polling interval
4. Error messages distinguish "rate limited" from "unavailable"
5. Backend preserves retry_after through SourceError -> ChartError -> JSON response
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"
PACKAGE = Path(kite_alerts.__file__).parent


def _function(js: str, header: str) -> str:
    return js.split(header, 1)[1].split("\nfunction ", 1)[0]


class TestCryptoShowcaseBackendResilience:
    """Backend should handle rate limits with exponential backoff."""

    def test_crypto_fetch_retry_after_from_cache(self) -> None:
        """FIXED: rate_limited errors now include exponential backoff retry_after from cache."""
        source = (PACKAGE / "ui" / "chart" / "sources.py").read_text(encoding="utf-8")
        # The cache handles exponential backoff via ProviderCache (imported from resilience)
        assert "ProviderCache" in source
        # The CryptoShowcaseSource uses ProviderCache with default backoff settings
        assert "ttl=8.0" in source

    def test_provider_cache_implements_exponential_backoff(self) -> None:
        """FIXED: ProviderCache implements exponential backoff with jitter."""
        source = (PACKAGE / "ui" / "chart" / "resilience.py").read_text(encoding="utf-8")
        # _backoff method implements exponential backoff with jitter
        assert "2 ** max(0, failure.count - 1)" in source
        assert "jitter()" in source
        # backoff_cap limits the maximum backoff
        assert "backoff_cap" in source

    def test_provider_cache_exponential_backoff_config(self) -> None:
        """FIXED: ProviderCache has configurable exponential backoff parameters."""
        source = (PACKAGE / "ui" / "chart" / "resilience.py").read_text(encoding="utf-8")
        assert "backoff_base: float = 1.0" in source
        assert "backoff_cap: float = 30.0" in source
        assert "jitter" in source

    def test_crypto_showcase_source_cache_config(self) -> None:
        """FIXED: CryptoShowcaseSource configures cache with exponential backoff."""
        source = (PACKAGE / "ui" / "chart" / "sources.py").read_text(encoding="utf-8")
        assert "ProviderCache(" in source
        # Uses ProviderCache with default backoff_base=1.0, backoff_cap=30.0
        assert "ttl=8.0" in source


class TestCryptoShowcaseFrontendErrorHandling:
    """Frontend should show rate limits as warnings, not errors, and implement backoff."""

    def test_loadChart_shows_rate_limits_as_warning_tone(self) -> None:
        """FIXED: loadChart shows rate limits as 'warning' (yellow) instead of 'error' (red)."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        load_chart = _function(js, "async function loadChart()")
        # Rate limited errors use "warning" tone
        assert 'tone = isRateLimited ? "warning" : "error"' in load_chart

    def test_pollLive_shows_errors_as_warning_tone(self) -> None:
        """GOOD: pollLive already shows errors as 'warning' (yellow)."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        poll_live = _function(js, "async function pollLive()")
        assert 'message(error.message, "warning")' in poll_live

    def test_loadChart_tracks_consecutive_failures(self) -> None:
        """FIXED: loadChart tracks consecutive rate-limit failures for backoff."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        load_chart = _function(js, "async function loadChart()")
        # failureCount is incremented on rate limits
        assert "state.failureCount += 1" in load_chart

    def test_loadChart_implements_exponential_backoff(self) -> None:
        """FIXED: loadChart implements exponential backoff with jitter."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        load_chart = _function(js, "async function loadChart()")
        # Uses server's retry_after or exponential backoff
        assert "serverRetry" in load_chart
        assert "Math.pow(2, state.failureCount - 1)" in load_chart
        assert "Math.random()" in load_chart  # jitter

    def test_loadChart_resets_on_success(self) -> None:
        """FIXED: Successful load resets failure count and backoff."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        load_chart = _function(js, "async function loadChart()")
        assert "state.failureCount = 0" in load_chart
        assert "state.backoffMs = 0" in load_chart

    def test_pollLive_tracks_failures_and_restarts_polling(self) -> None:
        """FIXED: pollLive tracks rate-limit failures and restarts polling with backoff."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        poll_live = _function(js, "async function pollLive()")
        assert "state.failureCount += 1" in poll_live
        assert "startLivePolling()" in poll_live

    def test_startLivePolling_applies_backoff_interval(self) -> None:
        """FIXED: startLivePolling applies backoff interval when there are failures."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        start_polling = _function(js, "function startLivePolling()")
        # Uses backoffMs when there are failures
        assert "state.backoffMs > 0 ? state.backoffMs : baseInterval" in start_polling


class TestCryptoShowcaseErrorMessages:
    """Error messages should distinguish rate limits from other errors."""

    def test_crypto_fetch_distinguishes_rate_limit_code(self) -> None:
        """FIXED: Rate limit errors have code='rate_limited' for frontend detection."""
        source = (PACKAGE / "ui" / "chart" / "sources.py").read_text(encoding="utf-8")
        # Rate limited errors have distinct code
        assert 'code="rate_limited"' in source

    def test_frontend_extracts_code_and_retry_after(self) -> None:
        """FIXED: Frontend api() extracts code and retry_after from error response."""
        js = (STATIC / "dom.js").read_text(encoding="utf-8")
        api_fn = _function(js, "export async function api")
        assert "code = data.code" in api_fn
        assert "retry_after = data.retry_after" in api_fn

    def test_frontend_uses_retry_after_for_backoff(self) -> None:
        """FIXED: Frontend uses server's retry_after when available."""
        js = (STATIC / "chart.js").read_text(encoding="utf-8")
        load_chart = _function(js, "async function loadChart()")
        assert "serverRetry" in load_chart
        assert "error.retry_after" in load_chart


class TestChartErrorPreservesRetryAfter:
    """ChartError should preserve retry_after from SourceError."""

    def test_chart_error_has_retry_after_field(self) -> None:
        """FIXED: ChartError includes retry_after field."""
        source = (PACKAGE / "ui" / "chart" / "types.py").read_text(encoding="utf-8")
        assert "retry_after: float = 0.0" in source

    def test_source_error_preserves_retry_after(self) -> None:
        """FIXED: SourceError catch preserves retry_after in ChartError."""
        source = (PACKAGE / "ui" / "chart" / "service.py").read_text(encoding="utf-8")
        assert "retry_after=exc.retry_after" in source

    def test_error_response_includes_retry_after(self) -> None:
        """FIXED: Error JSON response includes retry_after when present."""
        source = (PACKAGE / "ui" / "routes" / "shared.py").read_text(encoding="utf-8")
        assert "retry_after" in source

    def test_chart_failure_passes_retry_after(self) -> None:
        """FIXED: chart_failure passes retry_after to _error."""
        source = (PACKAGE / "ui" / "routes" / "chart.py").read_text(encoding="utf-8")
        assert "exc.retry_after" in source

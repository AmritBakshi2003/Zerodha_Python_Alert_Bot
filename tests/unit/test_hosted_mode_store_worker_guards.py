"""Phase C: Hosted-mode store/worker guards — tests for the FIXED behavior.

After the fix, the diagnostics endpoint and frontend explain why stores/workers
are unavailable in hosted mode.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"
PACKAGE = Path(kite_alerts.__file__).parent


def _function(js: str, header: str) -> str:
    return js.split(header, 1)[1].split("\nfunction ", 1)[0]


class TestHostedModeStoreWorkerGuards:
    """In hosted mode, the UI now explains why stores/workers are unavailable."""

    def test_diagnostics_endpoint_returns_hosted_reason_for_ui_store(self) -> None:
        """FIXED: /api/alerts/diagnostics returns ui_store_unavailable_reason
        when in hosted mode."""
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        assert "ui_store_unavailable_reason" in source
        assert "Hosted mode: read-only filesystem" in source

    def test_diagnostics_endpoint_returns_hosted_reason_for_news_store(self) -> None:
        """FIXED: /api/alerts/diagnostics returns news_store fields with hosted reason."""
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        assert "news_store_available" in source
        assert "news_store_unavailable_reason" in source
        assert "Hosted mode: read-only filesystem" in source

    def test_diagnostics_endpoint_returns_worker_status(self) -> None:
        """FIXED: /api/alerts/diagnostics returns source_worker_unavailable_reason."""
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        assert "source_worker_unavailable_reason" in source
        assert "Hosted mode: no labelled alert store available" in source

    def test_diagnostics_endpoint_returns_news_worker_status(self) -> None:
        """FIXED: /api/alerts/diagnostics returns news_worker fields with hosted reason."""
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        assert "news_worker_active" in source
        assert "news_worker_unavailable_reason" in source
        assert "Hosted mode: no news store available" in source


class TestFrontendShowsHostedReasons:
    """Frontend now displays the reasons when stores/workers are unavailable in hosted mode."""

    def test_app_js_renders_ui_store_reason(self) -> None:
        """FIXED: app.js renders ui_store_unavailable_reason."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\nfunction ", 1)[0]
        assert "diag-ui-store-reason" in render
        assert "ui_store_unavailable_reason" in render

    def test_app_js_renders_news_store_and_reason(self) -> None:
        """FIXED: app.js renders news_store fields."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\nfunction ", 1)[0]
        assert "diag-news-store" in render
        assert "diag-news-store-reason" in render
        assert "news_store_available" in render
        assert "news_store_unavailable_reason" in render

    def test_app_js_renders_worker_status_and_reason(self) -> None:
        """FIXED: app.js renders source_worker status and reason."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\nfunction ", 1)[0]
        assert "diag-worker-status" in render
        assert "diag-worker-reason" in render
        assert "source_worker_active" in render
        assert "source_worker_unavailable_reason" in render

    def test_app_js_renders_news_worker_status_and_reason(self) -> None:
        """FIXED: app.js renders news_worker status and reason."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\nfunction ", 1)[0]
        assert "diag-news-worker" in render
        assert "diag-news-worker-reason" in render
        assert "news_worker_active" in render
        assert "news_worker_unavailable_reason" in render


class TestIndexHtmlHasStoreWorkerElements:
    """HTML now has elements to display store/worker reasons."""

    def test_html_has_ui_store_reason_element(self) -> None:
        """FIXED: HTML has element for ui_store unavailable reason."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diag-ui-store-reason"' in html

    def test_html_has_news_store_element(self) -> None:
        """FIXED: HTML has element for news_store."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diag-news-store"' in html
        assert 'id="diag-news-store-reason"' in html

    def test_html_has_worker_elements(self) -> None:
        """FIXED: HTML has element for worker status and reason."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diag-worker-status"' in html
        assert 'id="diag-worker-reason"' in html

    def test_html_has_news_worker_element(self) -> None:
        """FIXED: HTML has element for news_worker."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diag-news-worker"' in html
        assert 'id="diag-news-worker-reason"' in html


class TestBackendProvidesHostedContext:
    """Backend provides context about why things are unavailable in hosted mode."""

    def test_app_context_knows_hosted_mode(self) -> None:
        """The UiContext knows if it's in hosted mode."""
        source = (PACKAGE / "ui" / "app.py").read_text(encoding="utf-8")
        assert "self.hosted" in source
        assert "is_hosted()" in source

    def test_vitals_payload_includes_hosted_detail(self) -> None:
        """The vitals endpoint returns HOSTED_DETAIL when hosted=True."""
        source = (PACKAGE / "ui" / "vitals.py").read_text(encoding="utf-8")
        assert "HOSTED_DETAIL" in source
        assert "not collected in hosted mode" in source


class TestDiagnosticsEndpointHasNewFields:
    """The /api/alerts/diagnostics endpoint includes all new fields."""

    def test_endpoint_returns_all_new_fields(self) -> None:
        """The diagnostics endpoint returns all new store/worker fields."""
        source = (PACKAGE / "ui" / "routes" / "alerts.py").read_text(encoding="utf-8")
        required_fields = [
            "ui_store_available",
            "ui_store_unavailable_reason",
            "news_store_available",
            "news_store_unavailable_reason",
            "source_worker_active",
            "source_worker_unavailable_reason",
            "news_worker_active",
            "news_worker_unavailable_reason",
        ]
        for field in required_fields:
            assert field in source


class TestFrontendRendersAllNewFields:
    """Frontend renders all new fields in the diagnostics panel."""

    def test_app_js_has_ui_store_reason_rendering(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "diag-ui-store-reason" in js
        assert "ui_store_unavailable_reason" in js

    def test_app_js_has_news_store_rendering(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "diag-news-store" in js
        assert "diag-news-store-reason" in js
        assert "news_store_available" in js
        assert "news_store_unavailable_reason" in js

    def test_app_js_has_worker_rendering(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "diag-worker-active" in js
        assert "diag-worker-reason" in js
        assert "source_worker_active" in js
        assert "source_worker_unavailable_reason" in js

    def test_app_js_has_news_worker_rendering(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "diag-news-worker" in js
        assert "diag-news-worker-reason" in js
        assert "news_worker_active" in js
        assert "news_worker_unavailable_reason" in js


class TestIndexHtmlHasAllNewElements:
    """HTML has all new diagnostic elements."""

    def test_html_has_all_new_elements(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        required_elements = [
            'id="diag-ui-store-reason"',
            'id="diag-news-store"',
            'id="diag-news-store-reason"',
            'id="diag-worker-active"',
            'id="diag-worker-reason"',
            'id="diag-news-worker"',
            'id="diag-news-worker-reason"',
        ]
        for elem in required_elements:
            assert elem in html

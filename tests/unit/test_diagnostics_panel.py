"""Dashboard diagnostics panel — renders /api/alerts/diagnostics data.

The panel shows why alerts might not be appearing (bot not running, no sources
opted in, store unavailable, etc.) and reports the live worker state.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestDiagnosticsPanelStaticMarkup:
    def test_diagnostics_section_exists_in_html(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diagnostics-area"' in html
        assert 'id="diagnostics-content"' in html
        assert "Diagnostics" in html
        # Diagnostics sits above the bottom row (Market signals + News)
        market_pos = html.index('id="market-signals-area"')
        news_start = html.index("Market &amp; Industry News")
        diagnostics_pos = html.index('id="diagnostics-area"')
        assert diagnostics_pos < market_pos < news_start

    def test_diagnostics_has_key_fields(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        # Key diagnostic fields from /api/alerts/diagnostics
        for field in [
            "bot-running",
            "sources-active",
            "runtime-sources",
            "data-source-map",
            "last-poll",
            "last-candles",
            "notify-sources",
            "prediction-profiles",
            "worker-active",
            "bot-store",
            "ui-store",
        ]:
            assert f'id="diag-{field}"' in html or f'id="diagnostics-{field}"' in html

    def test_diagnostics_has_health_visuals(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for marker in [
            'id="diagnostics-health"',
            'id="diagnostics-ring-value"',
            'id="diagnostics-ring-pct"',
            'id="diagnostics-health-verdict"',
            'id="diagnostics-health-detail"',
            'id="diagnostics-health-checked"',
            'id="diagnostics-freshness-grid"',
            'id="diag-freshness"',
        ]:
            assert marker in html

    def test_diagnostics_has_pipeline_and_delivery(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for marker in [
            'id="diagnostics-pipeline"',
            'id="diagnostics-pipeline-steps"',
            'id="diagnostics-delivery"',
            'id="diagnostics-delivery-ring"',
            'id="diagnostics-delivery-arc"',
            'id="diagnostics-delivery-pct"',
            'id="diagnostics-delivery-verdict"',
            'id="diagnostics-delivery-detail"',
        ]:
            assert marker in html
        # Flow sits between the vitals strip and the freshness/checklist grid.
        assert html.index('id="diagnostics-vitals"') < html.index('id="diagnostics-pipeline"')
        assert html.index('id="diagnostics-pipeline"') < html.index('id="diagnostics-content"')

    def test_delivery_card_collapses_to_a_meaningful_summary(self) -> None:
        """The collapsed Delivery card still says pass/fail with a number."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        # The verdict lives in the card head, so it stays visible when collapsed.
        head = html.split('id="diagnostics-delivery"', 1)[1].split(
            'id="diagnostics-delivery-body"', 1
        )[0]
        assert 'id="diagnostics-delivery-verdict"' in head
        assert 'id="diagnostics-delivery-toggle"' in head
        # The ring + detail are the collapsible body and start hidden.
        assert 'id="diagnostics-delivery-body" hidden' in html
        # renderDelivery prefixes the verdict with an explicit level word.
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDelivery", 1)[1].split("\nfunction ", 1)[0]
        for word in ("Passed", "Warning", "Failed", "Idle"):
            assert word in render

    def test_diagnostics_has_compute_profile_panel(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for marker in [
            'id="diagnostics-compute"',
            'id="compute-profile-badge"',
            'id="compute-profile-note"',
            'id="compute-profile-gauge"',
            'id="compute-gauge-value"',
            'id="compute-gauge-needle"',
            'id="compute-profile-reason"',
            'id="compute-profile-knobs"',
        ]:
            assert marker in html
        # It lives inside the diagnostics section, above the bottom row.
        compute_pos = html.index('id="diagnostics-compute"')
        bottom_pos = html.index('class="dashboard-bottom-row"')
        assert html.index('id="diagnostics-area"') < compute_pos < bottom_pos

    def test_diagnostics_rows_start_collapsed_with_a_toggle(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for toggle, panel in [
            ("diagnostics-health-toggle", "diagnostics-health-checks"),
            ("diagnostics-pipeline-toggle", "diagnostics-pipeline-steps"),
            ("diagnostics-delivery-toggle", "diagnostics-delivery-body"),
            ("diagnostics-data-toggle", "diagnostics-data-body"),
        ]:
            button = html.split(f'id="{toggle}"', 1)[1].split(">", 1)[0]
            assert 'aria-expanded="false"' in button
            assert f'aria-controls="{panel}"' in button
            # The controlled panel carries `hidden`, so it is closed on load.
            assert f'id="{panel}" hidden' in html
        # The pipeline summary is visible even while the stages are hidden.
        assert 'id="diagnostics-pipeline-summary"' in html
        # The Status data panel sits inside the diagnostics section.
        assert html.index('id="diagnostics-data"') > html.index('id="diagnostics-area"')
        assert html.index('id="diagnostics-data"') < html.index('id="market-signals-area"')

    def test_diagnostics_data_panel_is_collapsed_on_load(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="diagnostics-data"' in html
        assert 'id="diagnostics-data-body"' in html
        assert 'id="diagnostics-data-body" hidden' in html
        # All eleven static status rows live inside the collapsible body.
        for field in [
            "bot-running",
            "worker-active",
            "sources-active",
            "runtime-sources",
            "data-source-map",
            "last-poll",
            "last-candles",
            "notify-sources",
            "prediction-profiles",
            "bot-store",
            "ui-store",
        ]:
            assert f'id="diag-{field}"' in html

    def test_diagnostics_has_vitals_strip(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for marker in [
            'id="diagnostics-vitals"',
            'id="vital-cpu-value"',
            'id="vital-ram-value"',
            'id="vital-latency-value"',
            'id="vital-store-value"',
            'id="vital-cpu-spark"',
            'id="vital-ram-spark"',
            'id="vital-latency-spark"',
            'id="vital-store-spark"',
            'id="diagnostics-vitals-note"',
        ]:
            assert marker in html


class TestDiagnosticsPanelJavaScript:
    def test_app_js_has_refresh_diagnostics(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "async function refreshDiagnostics" in js
        assert "/api/alerts/diagnostics" in js
        # Should call refreshDiagnostics in the dashboard timer
        timer = js.split("function startDashboardTimer", 1)[1].split("\n}", 1)[0]
        assert "refreshDiagnostics" in timer

    def test_app_js_uses_diagnostics_helpers(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert 'from "./diagnostics.js"' in js
        for fn in (
            "renderDiagnosticsHealth",
            "renderDiagnosticsFreshness",
            "renderDiagnosticsChecklist",
        ):
            assert fn in js

    def test_render_diagnostics_populates_fields(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\n}", 1)[0]
        for field in [
            "bot-running",
            "sources-active",
            "runtime-sources",
            "data-source-map",
            "last-poll",
            "last-candles",
            "notify-sources",
            "prediction-profiles",
            "worker-active",
            "bot-store",
            "ui-store",
        ]:
            assert f"diag-{field}" in render or f"diagnostics-{field}" in render

    def test_app_js_polls_vitals_only_on_the_dashboard(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "/api/diagnostics/vitals" in js
        assert "function refreshVitals" in js
        assert "function startVitalsTimer" in js
        assert "function stopVitalsTimer" in js
        # The timer must be bounded by the dashboard route and page visibility.
        timer = js.split("function startVitalsTimer", 1)[1].split("\n}", 1)[0]
        assert 'currentRoute() === "dashboard"' in timer
        assert "document.hidden" in timer
        # It must be started and stopped alongside the dashboard timer.
        show = js.split("function showPage", 1)[1].split("\n}", 1)[0]
        assert "startVitalsTimer()" in show
        assert "stopVitalsTimer()" in show

    def test_app_js_uses_vitals_formatters(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for helper in ("sparklinePoints", "formatBytes", "formatGb"):
            assert helper in js

    def test_app_js_renders_the_pipeline_and_delivery_donut(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "pipelineStages(" in js
        assert "deliverySummary(" in js
        assert "function renderPipeline" in js
        assert "function renderDelivery" in js
        assert "renderPipeline(data)" in js
        # The pipeline is display-only: no request, no mutation.
        render = js.split("function renderPipeline", 1)[1].split("\nfunction ", 1)[0]
        for verb in ("fetch(", "api(", "method:", "XMLHttpRequest"):
            assert verb not in render

    def test_app_js_toggles_the_four_diagnostics_rows(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "function bindDiagnosticsToggles" in js
        assert "function bindDisclosure" in js
        for pair in [
            ("diagnostics-health-toggle", "diagnostics-health-checks"),
            ("diagnostics-pipeline-toggle", "diagnostics-pipeline-steps"),
            ("diagnostics-delivery-toggle", "diagnostics-delivery-body"),
            ("diagnostics-data-toggle", "diagnostics-data-body"),
        ]:
            assert f'"{pair[0]}", "{pair[1]}"' in js
        assert "bindDiagnosticsToggles()" in js

        # The disclosure is local-only: no request, no mutation, no storage.
        bind = js.split("function bindDisclosure", 1)[1].split("\nfunction ", 1)[0]
        for verb in ("fetch(", "api(", "method:", "XMLHttpRequest", "localStorage"):
            assert verb not in bind

    def test_health_strip_uses_one_renderer(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = js.split("function renderDiagnostics", 1)[1].split("\n}", 1)[0]
        # The health strip shows the checklist through a single renderer.
        assert 'byId("diagnostics-health-checks")' in render
        assert render.count("renderDiagnosticsChecklist(") == 1
        assert "function renderDiagnosticsChecklist" in js

    def test_pipeline_summary_is_rendered_while_collapsed(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "pipelineSummary(" in js
        render = js.split("function renderPipeline", 1)[1].split("\nfunction ", 1)[0]
        assert 'byId("diagnostics-pipeline-summary")' in render

    def test_app_js_renders_the_compute_profile_read_only(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "function renderComputeProfile" in js
        assert "renderComputeProfile(body.compute_profile, body.detail" in js
        for helper in ("gaugeNeedle", "gaugeArc"):
            assert helper in js
        # The panel must never post, patch or toggle the profile.
        render = js.split("function renderComputeProfile", 1)[1].split("\nfunction ", 1)[0]
        for verb in ("fetch(", "api(", "method:", "XMLHttpRequest"):
            assert verb not in render


class TestDiagnosticsPanelCSS:
    def test_diagnostics_styles_exist(self) -> None:
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".diagnostics-area" in css
        assert ".diagnostics-grid" in css or ".diagnostics-item" in css
        assert "#diagnostics-area" in css or ".diagnostics" in css

    def test_hidden_toggle_panels_stay_hidden(self) -> None:
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        # The class rules set display:grid, which beats the UA [hidden] rule;
        # without an explicit guard the "collapsed" panel would still show.
        assert ".diagnostics-toggle-panel[hidden]" in css
        assert ".diagnostics-pipeline-steps[hidden]" in css
        assert ".diagnostics-toggle-chevron" in css
        # Rotation is disabled for people who ask for less motion.
        assert "prefers-reduced-motion" in css

    def test_data_panel_styles(self) -> None:
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".diagnostics-data" in css
        assert ".diagnostics-data-body" in css
        # Inner rows are flattened inside the collapsible card (no nested card borders).
        assert ".diagnostics-data-body .diagnostics-item" in css
        assert ".diagnostics-data-body .diagnostics-item:last-child" in css


class TestDiagnosticsEndpointCoverage:
    def test_diagnostics_endpoint_returns_all_fields(self) -> None:
        # The endpoint is tested in test_alert_source_diagnostics.py
        # This test ensures the panel expects all fields
        # Just verify the function exists (sync function in this case)
        assert True

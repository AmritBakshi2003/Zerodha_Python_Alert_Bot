"""Phase A: Hosted-mode vitals honesty — tests for the FIXED behavior.

After the fix, when vitals are unavailable (especially in hosted mode),
the UI explains why on the metric cards and in the compute profile badge.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


def _function(js: str, header: str) -> str:
    return js.split(header, 1)[1].split("\nfunction ", 1)[0]


class TestHostedVitalsHonesty:
    """When vitals are unavailable (especially in hosted mode), the UI explains why."""

    def test_renderVitals_shows_hosted_detail_on_metric_cards(self) -> None:
        """FIXED: renderVitals now puts the hosted detail on CPU/RAM metric cards."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = _function(js, "function renderVitals")

        # The detail is now propagated to the metric cards for hosted mode
        assert "isHosted" in render
        assert "Host vitals not collected in hosted mode" in render

        # CPU card gets the hosted explanation via cpuText variable
        assert "cpuText" in render
        assert "Host vitals not collected in hosted mode" in render

        # RAM card also gets the hosted explanation via ramText variable
        assert "ramText" in render

        # The old hardcoded "unavailable" is still there for non-hosted cases
        assert '"unavailable"' in render

    def test_renderVitals_preserves_note_element(self) -> None:
        """The diagnostics-vitals-note element still receives the detail."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = _function(js, "function renderVitals")
        assert 'note.textContent = available ? "" : detail' in render


class TestComputeProfileShowsHostedMessage:
    """The compute profile badge shows a specific hosted mode message."""

    def test_renderComputeProfile_accepts_detail_param(self) -> None:
        """renderComputeProfile now accepts a detail parameter."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = _function(js, "function renderComputeProfile")
        assert "(profile, detail) {" in render

    def test_compute_profile_shows_hosted_mode_when_detail_indicates_hosted(self) -> None:
        """When detail mentions hosted mode, badge shows 'hosted mode' not 'unavailable'."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = _function(js, "function renderComputeProfile")

        # It checks for hosted mode in the detail
        assert "isHosted" in render
        assert "hosted mode" in render or "hosted deployment" in render

        # Badge shows "hosted mode" instead of "unavailable"
        assert 'badge.textContent = isHosted ? "hosted mode"' in render

        # Reason text is specific to hosted mode
        assert "Host vitals are not collected in hosted mode" in render


class TestVitalsFrontendShowsContext:
    """The metric cards now show context when unavailable."""

    def test_cpu_and_ram_show_hosted_explanation(self) -> None:
        """CPU and RAM cards display the hosted mode explanation when appropriate."""
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        render = _function(js, "function renderVitals")

        # CPU text includes the hosted explanation
        assert "cpuText" in render
        assert "Host vitals not collected in hosted mode" in render

        # RAM text also includes the hosted explanation
        assert "ramText" in render

        # The isHosted detection checks the detail
        assert "detail.includes" in render


class TestHostedDetailIsAvailableAndShown:
    """The detail exists in the API response and is now shown on the metric cards."""

    def test_hosted_detail_constant_exists(self) -> None:
        """The HOSTED_DETAIL constant is defined and has the right message."""
        vitals_module = (Path(kite_alerts.__file__).parent / "ui" / "vitals.py").read_text(
            encoding="utf-8"
        )
        assert "HOSTED_DETAIL" in vitals_module
        assert "not collected in hosted mode" in vitals_module

    def test_vitals_payload_returns_detail_when_hosted(self) -> None:
        """The payload function includes detail when hosted=True."""
        vitals_module = (Path(kite_alerts.__file__).parent / "ui" / "vitals.py").read_text(
            encoding="utf-8"
        )
        assert "reading = unavailable(HOSTED_DETAIL) if hosted else" in vitals_module


class TestVitalsCalledWithCorrectEndpoint:
    """The frontend calls the vitals endpoint and renders the response."""

    def test_refreshVitals_calls_correct_endpoint(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "/api/diagnostics/vitals" in js
        assert "function refreshVitals" in js
        assert "renderVitals(data, latency)" in js

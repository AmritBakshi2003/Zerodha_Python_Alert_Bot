"""Static guarantees for the hosted (read-only) front end (H1 / CP3).

These tests run on the shipped ``static/`` files, so they need neither a server
nor a browser: they pin the gating the Node and Playwright tests exercise at
runtime.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


class TestHostedFrontEnd:
    def test_the_banner_exists_and_starts_hidden(self) -> None:
        html = read("index.html")
        assert 'id="hosted-banner"' in html
        banner = html.split('id="hosted-banner"', 1)[1].split(">", 1)[0]
        assert "hidden" in banner
        assert 'role="status"' in banner
        assert 'id="hosted-banner-text"' in html

    def test_app_js_applies_the_mode_from_about(self) -> None:
        app = read("app.js")
        assert 'import { HOSTED_BANNER_TEXT, isHosted, navRouteVisible } from "./hosted.js";' in app
        assert "applyHostedMode(data)" in app
        assert 'document.body.classList.add("is-hosted")' in app
        assert "navRouteVisible(true, route)" in app

    def test_chart_js_uses_the_shared_gates(self) -> None:
        chart = read("chart.js")
        for name in (
            "preferredSource",
            "shouldOpenLiveStream",
            "shouldShowWatchlist",
            "sourceAllowed",
        ):
            assert name in chart, name
        assert "state.hosted = Boolean(about && about.hosted === true)" in chart

    def test_css_hides_every_writable_control(self) -> None:
        css = read("styles.css")
        assert ".hosted-banner" in css
        assert "body.is-hosted" in css
        for selector in (
            "#settings-save",
            "#connect-save",
            "#connect-start",
            "#test-alert-button",
            "#watchlist-add",
        ):
            assert selector in css, selector

    def test_hosted_module_is_pure_and_loads_no_network(self) -> None:
        hosted = read("hosted.js")
        assert "fetch(" not in hosted
        assert "EventSource" not in hosted
        assert "export function isHosted" in hosted

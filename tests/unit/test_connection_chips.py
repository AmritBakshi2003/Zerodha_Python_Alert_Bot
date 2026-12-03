"""Navbar status pill and the rotating Kite/Upstox connection chips.

The navbar pill shows only the bot state. The connection chip area shows both
Kite and Upstox, swapping every 10 seconds with a smooth cross-fade.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestNavbarStatusPill:
    def test_navbar_pill_has_no_kite_indicator(self) -> None:
        """The navbar pill shows only bot state — Kite has its own chip."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        pill = html.split('id="navbar-status-text"', 1)[1].split("</span>", 1)[0]
        assert "Bot:" in pill
        assert "Kite:" not in pill

    def test_both_connection_chips_exist(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="connection-chip"' in html  # Kite (kept id for existing JS)
        assert 'id="upstox-chip"' in html
        assert 'id="connection-chips"' in html


class TestConnectionChipRotation:
    def test_rotation_function_exists(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "function startConnectionChipRotation" in js

    def test_rotation_interval_is_ten_seconds(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        fn = js.split("function startConnectionChipRotation", 1)[1].split("\n}", 1)[0]
        assert "10000" in fn

    def test_rotation_is_started_on_init(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        init = js.split("function init()", 1)[1].split("\n}", 1)[0]
        assert "startConnectionChipRotation" in init

    def test_cross_fade_css_exists(self) -> None:
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        block = css.split(".connection-chips .connection-chip", 1)[1].split("}", 1)[0]
        assert "opacity" in block
        assert "transition" in block

    def test_upstox_chip_state_is_from_api(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "upstox_available" in js

"""Dashboard dead-code guard.

D8/D9 (chart cards surviving the hero poll, hero empty states) are obsolete:
the chart grid and the prediction hero were removed from the dashboard. What
remains here is the D10 cleanup, so the dead helpers cannot creep back.
"""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


class TestDeadDashboardCodeRemoved:
    """Dead helpers and removed sections are cleaned up."""

    def test_escape_html_helper_removed(self) -> None:
        assert "function escapeHtml" not in _read("app.js")

    def test_today_alerts_css_removed(self) -> None:
        assert ".today-alerts" not in _read("styles.css")

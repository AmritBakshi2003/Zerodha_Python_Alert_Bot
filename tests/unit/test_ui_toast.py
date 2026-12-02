"""The UI confirmation toast is separate from market-signal alerts."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src/kite_alerts/ui/static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_ui_toast_element_is_unique_and_live() -> None:
    html = _read("index.html")
    ids = re.findall(r'id="([^"]+)"', html)
    assert ids.count("ui-toast") == 1
    assert Counter(ids)["ui-toast"] == 1
    tag = re.search(r"<[^>]*id=\"ui-toast\"[^>]*>", html)
    assert tag is not None
    assert 'role="status"' in tag.group(0)
    assert 'aria-live="polite"' in tag.group(0)
    assert "hidden" in tag.group(0)


def test_market_signal_toast_is_untouched() -> None:
    """The existing alert-toast belongs to market signals, not UI confirmations."""
    app = _read("app.js")
    assert 'byId("alert-toast")' in app
    for name in ("chart.js", "settings.js", "connect.js"):
        assert "alert-toast" not in _read(name)


def test_toast_module_has_pure_helpers() -> None:
    toast = _read("toast.js")
    assert "export function createToaster(" in toast
    assert "export function notify(" in toast
    assert "textContent" in toast


def test_six_confirmations_use_notify() -> None:
    chart = _read("chart.js")
    settings = _read("settings.js")
    app = _read("app.js")
    connect = _read("connect.js")
    assert "notify(" in chart  # alert enable/disable + watchlist add/remove
    assert "notify(" in settings  # save + test alert
    assert "notify(" in app  # news refresh
    assert "notify(" in connect  # redirect URL copy


def test_toast_slides_in_and_respects_reduced_motion() -> None:
    css = _read("styles.css")
    assert "@keyframes" in css
    assert "translate" in css
    assert "prefers-reduced-motion" in css

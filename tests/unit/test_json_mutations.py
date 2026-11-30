"""Browser JSON mutations must be sent and failed safely.

The local server log showed a browser PUT to /api/news/keywords crashing the
validation-error handler with `TypeError: bytes is not JSON serializable`.
Two causes: dom.js never sets a JSON Content-Type (fetch defaults to
text/plain), and the handler echoed the raw error `input` (bytes, and possibly
a secret) into the response.
"""

from __future__ import annotations

from pathlib import Path

from unit.ui_support import BASE_URL, DashboardClient

from kite_alerts.ui.app import build_context, create_app

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "kite_alerts" / "ui" / "static"


def test_api_helper_declares_json_for_string_bodies() -> None:
    js = (STATIC / "dom.js").read_text(encoding="utf-8")
    assert '"Content-Type": "application/json"' in js


def test_invalid_json_body_returns_a_safe_422(tmp_path: Path) -> None:
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        response = client.put(
            "/api/news/keywords/1",
            content=b"not-json",
            headers={"content-type": "text/plain"},
        )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list)
    for error in detail:
        assert "input" not in error
        assert "msg" in error

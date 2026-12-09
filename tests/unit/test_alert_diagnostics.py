"""A1: a read-only endpoint explains why the alert surfaces are empty."""

from __future__ import annotations

from pathlib import Path

from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.history import EMPTY_MESSAGE
from unit.ui_support import BASE_URL, DashboardClient


def test_diagnostics_reports_both_producers(tmp_path: Path) -> None:
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        response = client.get("/api/alerts/diagnostics")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert isinstance(data["checked_at"], str)
    assert data["checked_at"]
    assert data["bot_running"] is False
    assert data["sources_active"] == []
    assert data["source_worker_active"] is False
    assert any("bot process" in reason for reason in data["reasons"])
    assert any("chart alert source" in reason for reason in data["reasons"])


def test_empty_copy_points_to_the_real_producers() -> None:
    assert "kite-alerts run" in EMPTY_MESSAGE
    assert "not saved here" in EMPTY_MESSAGE
    assert "Try the demo player" not in EMPTY_MESSAGE


def test_build_context_injects_clock_into_history_reader(tmp_path: Path) -> None:
    from kite_alerts.core.clock import FrozenClock

    frozen = FrozenClock("2026-11-16 09:14:00")
    context = build_context(
        env_file=tmp_path / ".env",
        db_path=tmp_path / "alerts.db",
        clock=frozen,
    )
    assert context.history.clock is frozen

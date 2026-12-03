"""Alert pair opt-in accepts the full NSE universe, not the 14 hardcoded defaults."""

from __future__ import annotations

from pathlib import Path

import pytest

from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient


@pytest.fixture
def quiet_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SourceAlertWorker, "start", lambda self: None)


class TestPairOptInFullUniverse:
    @pytest.mark.parametrize("source", ["nse_delayed", "nse_live", "nse_model"])
    def test_listed_nse_symbol_can_opt_in(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch, source: str
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        monkeypatch.setattr(context.chart, "candles", lambda *a, **k: {"candles": []})
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            response = client.post(
                "/api/alerts/sources",
                json={"source": source, "symbol": "NSE:VEDL", "enabled": True},
            )
        assert response.status_code == 200, response.text
        assert any("NSE:VEDL" in pair for pair in response.json()["pairs"])

    def test_unsafe_symbol_is_still_rejected(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        monkeypatch.setattr(context.chart, "candles", lambda *a, **k: {"candles": []})
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            response = client.post(
                "/api/alerts/sources",
                json={"source": "nse_delayed", "symbol": "NSE:BAD!SYMBOL", "enabled": True},
            )
        assert response.status_code == 422

    def test_fixed_crypto_universe_is_still_enforced(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        monkeypatch.setattr(context.chart, "candles", lambda *a, **k: {"candles": []})
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            response = client.post(
                "/api/alerts/sources",
                json={"source": "crypto_showcase", "symbol": "NOTACOIN", "enabled": True},
            )
        assert response.status_code == 422

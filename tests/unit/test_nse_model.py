"""P17: NSE model signal profile — opt-in, labelled, all NSE charts."""

from __future__ import annotations

import pandas as pd
import pytest

from kite_alerts.config.settings import Settings
from kite_alerts.core.models import Side
from kite_alerts.prediction.nse_model import evaluate_nse, forecast_direction, nse_targets


def _frame(direction: int = 1, n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2026-11-30 09:15", periods=n, freq="min", tz="Asia/Kolkata")
    values = [100 + direction * i for i in range(n)]
    return pd.DataFrame(
        {
            "open": values,
            "high": [v + 1 for v in values],
            "low": [v - 1 for v in values],
            "close": values,
            "volume": [1000] * n,
            "oi": [0] * n,
        },
        index=idx,
    )


class TestNseModel:
    def test_forecast_direction(self) -> None:
        assert forecast_direction(_frame(1))[0] == 1
        assert forecast_direction(_frame(-1))[0] == -1
        assert forecast_direction(_frame(0))[0] == 0

    def test_alert_is_labelled_for_the_model(self) -> None:
        alert = evaluate_nse("NSE:TITAN", _frame(1))
        assert alert is not None
        assert alert.badge == "DELAYED-MODEL"
        assert alert.source_id == "nse_model"
        assert alert.side is Side.BUY
        assert "nse_model|" in alert.dedup_key

    def test_targets_include_every_configured_nse_symbol(self) -> None:
        settings = Settings(symbols=("NSE:TITAN", "NSE:INFY", "NSE:RELIANCE", "NFO:NIFTY-FUT"))
        targets = nse_targets(settings)
        assert "NSE:TITAN" in targets
        assert "NSE:INFY" in targets
        assert "NSE:RELIANCE" in targets
        assert "NFO:NIFTY-FUT" not in targets


class TestNseModelWiring:
    def test_opted_in_profile_joins_the_alert_worker(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from kite_alerts.ui.app import build_context

        monkeypatch.setenv("KITE_ALERTS_PREDICTION_PROFILES", "nse_model")
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        assert context.source_alert_worker is not None
        assert "nse_model" in context.source_alert_worker.sources

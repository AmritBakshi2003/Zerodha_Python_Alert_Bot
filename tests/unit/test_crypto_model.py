"""P18: crypto model signal profile — opt-in, labelled, all crypto pairs."""

from __future__ import annotations

import pandas as pd
import pytest

from kite_alerts.core.models import Side
from kite_alerts.prediction.crypto_model import (
    crypto_targets,
    evaluate_crypto,
    forecast_direction,
)


def _frame(direction: int = 1, n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2026-11-30 00:00", periods=n, freq="min", tz="UTC")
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


class TestCryptoModel:
    def test_forecast_direction(self) -> None:
        assert forecast_direction(_frame(1))[0] == 1
        assert forecast_direction(_frame(-1))[0] == -1
        assert forecast_direction(_frame(0))[0] == 0

    def test_alert_is_labelled_for_the_model(self) -> None:
        alert = evaluate_crypto("BTC", _frame(1))
        assert alert is not None
        assert alert.badge == "SHOWCASE-MODEL"
        assert alert.source_id == "crypto_model"
        assert alert.side is Side.BUY
        assert "crypto_model|" in alert.dedup_key

    def test_targets_cover_every_crypto_pair(self) -> None:
        targets = crypto_targets()
        assert len(targets) >= 10
        for symbol in ("BTC", "ETH", "LTC", "SOL", "XRP"):
            assert symbol in targets
        assert not any(str(s).startswith("NSE:") for s in targets)


class TestCryptoModelWiring:
    def test_opted_in_profile_joins_the_alert_worker(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from kite_alerts.ui.app import build_context

        monkeypatch.setenv("KITE_ALERTS_PREDICTION_PROFILES", "crypto_model")
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        assert context.source_alert_worker is not None
        assert "crypto_model" in context.source_alert_worker.sources

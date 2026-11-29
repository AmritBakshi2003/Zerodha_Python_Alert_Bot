"""P16: prediction-algorithm profiles — opt-in, labelled, order-free."""

from __future__ import annotations

from pathlib import Path

import pytest

from kite_alerts.config.settings import load_settings
from kite_alerts.prediction.profiles import (
    PREDICTION_PROFILES,
    enabled_prediction_profiles,
)

ROOT = Path(__file__).resolve().parents[2]


class TestPredictionProfiles:
    def test_profiles_are_labelled_and_display_only(self) -> None:
        assert set(PREDICTION_PROFILES) == {"nse_model", "crypto_model"}
        nse = PREDICTION_PROFILES["nse_model"]
        crypto = PREDICTION_PROFILES["crypto_model"]
        assert nse.badge == "DELAYED-MODEL"
        assert crypto.badge == "SHOWCASE-MODEL"
        assert nse.execution is False
        assert crypto.execution is False
        assert "pandas-ta" in nse.libraries
        assert "skforecast" in nse.libraries
        assert "ccxt" in crypto.libraries
        assert "NeuralForecast" in crypto.libraries

    def test_profiles_are_opt_in_only(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("KITE_ALERTS_PREDICTION_PROFILES", raising=False)
        assert enabled_prediction_profiles() == ()
        monkeypatch.setenv("KITE_ALERTS_PREDICTION_PROFILES", "nse_model, crypto_model")
        assert enabled_prediction_profiles() == ("nse_model", "crypto_model")

    def test_env_key_is_a_known_setting(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_ALERTS_PREDICTION_PROFILES=nse_model\n", encoding="utf-8")
        settings = load_settings(env)
        assert settings.prediction_profiles == "nse_model"
        assert settings.env_warnings == ()


class TestPredictionGuardrails:
    def test_prediction_modules_contain_no_order_apis(self) -> None:
        sources = list((ROOT / "src/kite_alerts/prediction").glob("*.py"))
        assert sources
        forbidden = (
            "place_order",
            "modify_order",
            "cancel_order",
            "create_order",
            "create_market_buy_order",
            "create_market_sell_order",
            "open_position",
        )
        for path in sources:
            text = path.read_text(encoding="utf-8").lower()
            for name in forbidden:
                assert name not in text, (path.name, name)

    def test_research_doc_records_libraries_and_constraints(self) -> None:
        text = (ROOT / "docs/prediction-algorithms.md").read_text(encoding="utf-8")
        for name in ("pandas-ta", "yfinance", "skforecast", "ccxt", "NeuralForecast", "freqtrade"):
            assert name in text
        assert "no order apis" in text.lower()
        assert "data endpoints only" in text.lower()

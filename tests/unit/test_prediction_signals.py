"""A3: opt-in prediction profiles become labelled, display-only signal lanes."""

from __future__ import annotations

import pandas as pd

from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_alerts import SOURCE_PROFILES, enabled_sources, evaluate_frame
from unit.ui_support import BASE_URL, DashboardClient


def _frame(n: int = 80) -> pd.DataFrame:
    # A flat series with one decisive up-close: EMA9 crosses EMA21 and the MACD
    # histogram turns up, giving two agreeing votes and no opposing vote.
    close = [100.0] * (n - 1) + [110.0]
    idx = pd.date_range("2026-11-30 09:15", periods=n, freq="min", tz="Asia/Kolkata")
    return pd.DataFrame(
        {
            "open": close,
            "high": [value + 1 for value in close],
            "low": [value - 1 for value in close],
            "close": close,
            "volume": [1000] * n,
        },
        index=idx,
    )


def test_prediction_flag_activates_only_its_lane() -> None:
    env = {"KITE_ALERTS_PREDICTION_PROFILES": "nse_model"}
    assert enabled_sources(environ=env) == ("nse_model",)
    assert enabled_sources(environ={}) == ()


def test_model_profile_is_labelled_and_display_only() -> None:
    profile = SOURCE_PROFILES["nse_model"]
    assert profile.badge == "DELAYED-MODEL"
    assert "model" in profile.market.lower()
    assert "oi" not in profile.rule_ids

    alert = evaluate_frame("nse_model", "NSE:TEST", _frame())
    assert alert is not None
    assert alert.badge == "DELAYED-MODEL"


def test_diagnostics_no_longer_calls_enabled_profiles_inert(tmp_path) -> None:
    env = tmp_path / ".env"
    env.write_text("KITE_ALERTS_PREDICTION_PROFILES=crypto_model\n", encoding="utf-8")
    context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
    with DashboardClient(create_app(context), base_url=BASE_URL) as client:
        data = client.get("/api/alerts/diagnostics").json()
    assert data["prediction_profiles"] == ["crypto_model"]
    assert "crypto_model" in data["sources_active"]
    assert not any("not wired" in reason for reason in data["reasons"])

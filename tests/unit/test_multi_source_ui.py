from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from kite_alerts.core.clock import IST
from kite_alerts.core.models import Side
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_alerts import SourceAlert
from unit.ui_support import BASE_URL


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz=IST).replace(second=0, microsecond=0)


@pytest.fixture
def labelled_client(tmp_path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KITE_ALERTS_ALERT_SOURCES", "nse_delayed,crypto_showcase")
    monkeypatch.setenv("KITE_ALERTS_NOTIFY_SOURCES", "nse_delayed")
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    assert context.ui_alert_store is not None
    assert context.source_alert_worker is not None
    assert context.source_alert_worker.sources == ("nse_delayed", "crypto_showcase")
    context.ui_alert_store.record(
        SourceAlert(
            source_id="nse_delayed",
            symbol="NSE:TEST",
            side=Side.BUY,
            ts=_now(),
            price=101.0,
            reasons=("EMA fast crossed above slow",),
            rules_used=("ema_cross",),
            rules_available=3,
        )
    )
    context.ui_alert_store.record(
        SourceAlert(
            source_id="crypto_showcase",
            symbol="BTC",
            side=Side.SELL,
            ts=_now() + pd.Timedelta(minutes=1),
            price=25000.0,
            reasons=("RSI in sell zone",),
            rules_used=("rsi_zone",),
            rules_available=3,
        )
    )
    return TestClient(create_app(context), base_url=BASE_URL)


class TestLabelledAlertRoutes:
    def test_ui_alerts_are_labelled_with_source_badge_and_market(
        self, labelled_client: TestClient
    ) -> None:
        payload = labelled_client.get("/api/ui-alerts").json()
        assert payload["available"] is True
        assert len(payload["items"]) == 2
        for item in payload["items"]:
            assert item["source"] in {"nse_delayed", "crypto_showcase"}
            assert item["badge"] in {"DELAYED", "SHOWCASE"}
            assert item["market"]
        assert {item["badge"] for item in payload["items"]} == {"DELAYED", "SHOWCASE"}

    def test_source_filter_and_today_context_prioritise_latest(
        self, labelled_client: TestClient
    ) -> None:
        one = labelled_client.get("/api/ui-alerts", params={"source": "nse_delayed"}).json()
        assert len(one["items"]) == 1
        assert one["items"][0]["badge"] == "DELAYED"

        today = labelled_client.get("/api/ui-alerts/today").json()
        assert len(today["items"]) == 2
        assert [row["ts"] for row in today["items"]] == sorted(
            (row["ts"] for row in today["items"]), reverse=True
        )
        assert today["latest"]["badge"] == "SHOWCASE"
        assert today["latest"]["market"]

    def test_chart_markers_are_labelled_and_source_scoped(
        self, labelled_client: TestClient
    ) -> None:
        markers = labelled_client.get(
            "/api/chart/alerts", params={"source": "nse_delayed", "symbol": "NSE:TEST"}
        ).json()
        assert markers["ok"] is True
        assert len(markers["alerts"]) == 1
        row = markers["alerts"][0]
        assert row["side"] == "BUY"
        assert row["badge"] == "DELAYED"
        assert row["source"] == "nse_delayed"
        assert row["message"]

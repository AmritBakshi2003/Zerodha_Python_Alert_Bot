"""Phase 4: the dashboard keeps two distinct alert areas.

Area 1 (Bot alerts) reads the bot's own history. Area 2 (Market signals) reads
only the labelled, display-only store. The two lists are never merged, so a
delayed or crypto signal cannot appear as a bot alert (or the reverse).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import kite_alerts
from kite_alerts.core.clock import IST
from kite_alerts.core.models import Side
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_alerts import SourceAlert
from unit.ui_support import BASE_URL, make_alert, seed_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz=IST).replace(second=0, microsecond=0)


def _source_alert(source_id: str, symbol: str, side: Side, *, minutes: int = 0) -> SourceAlert:
    return SourceAlert(
        source_id=source_id,
        symbol=symbol,
        side=side,
        ts=_now() + pd.Timedelta(minutes=minutes),
        price=100.0 + minutes,
        reasons=("test reason",),
        rules_used=("ema_cross",),
        rules_available=3,
    )


@pytest.fixture
def two_area_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KITE_ALERTS_ALERT_SOURCES", "nse_delayed,crypto_showcase")
    seed_alerts(
        tmp_path / "alerts.db",
        [
            make_alert(
                symbol="NSE:BOT",
                side=Side.BUY,
                when=_now().strftime("%Y-%m-%d %H:%M"),
                price=101.0,
            )
        ],
    )
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    assert context.ui_alert_store is not None
    assert context.source_alert_worker is not None
    context.ui_alert_store.record(_source_alert("nse_delayed", "NSE:TEST", Side.BUY))
    context.ui_alert_store.record(_source_alert("crypto_showcase", "BTC", Side.SELL, minutes=1))
    return TestClient(create_app(context), base_url=BASE_URL)


class TestMarketSignalsAreLabelledOnly:
    def test_today_never_merges_bot_alerts(self, two_area_client: TestClient) -> None:
        body = two_area_client.get("/api/ui-alerts/today").json()
        assert [row["source"] for row in body["items"]] == ["crypto_showcase", "nse_delayed"]
        assert all(row["source"] != "kite_live" for row in body["items"])
        assert body["latest"]["symbol"] == "BTC"

    def test_bot_history_keeps_its_own_lane(self, two_area_client: TestClient) -> None:
        body = two_area_client.get("/api/alerts/history", params={"source": "kite_live"}).json()
        assert [row["symbol"] for row in body["items"]] == ["NSE:BOT"]

    @pytest.mark.parametrize(
        ("params", "expected"),
        [
            ({"source": "crypto_showcase"}, ["BTC"]),
            ({"symbol": "NSE:TEST"}, ["NSE:TEST"]),
            ({"side": "buy"}, ["NSE:TEST"]),
        ],
    )
    def test_source_symbol_and_side_filters(
        self, two_area_client: TestClient, params: dict[str, str], expected: list[str]
    ) -> None:
        body = two_area_client.get("/api/ui-alerts/today", params=params).json()
        assert [row["symbol"] for row in body["items"]] == expected

    def test_unknown_source_and_bad_side_are_rejected(self, two_area_client: TestClient) -> None:
        assert (
            two_area_client.get("/api/ui-alerts/today", params={"source": "kite_live"}).status_code
            == 422
        )
        assert (
            two_area_client.get("/api/ui-alerts/today", params={"side": "HOLD"}).status_code == 422
        )

    def test_available_sources_carry_their_active_flag_and_symbols(
        self, two_area_client: TestClient
    ) -> None:
        body = two_area_client.get("/api/ui-alerts/today").json()
        sources = {item["id"]: item for item in body["sources"]}
        assert sources["nse_delayed"]["active"] is True
        assert sources["crypto_showcase"]["active"] is True
        assert sources["forex"]["active"] is False
        assert sources["forex"]["badge"] == "LIVE"
        assert body["symbols"] == ["BTC", "NSE:TEST"]

    def test_an_empty_day_is_still_a_valid_market_signals_payload(self, tmp_path: Path) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        with TestClient(create_app(context), base_url=BASE_URL) as client:
            body = client.get("/api/ui-alerts/today").json()
        assert body["items"] == []
        assert body["latest"] is None
        assert body["message"]
        assert body["sources"]
        assert all("active" in source for source in body["sources"])


class TestDashboardStaticMarkup:
    def test_dashboard_sections_exist(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="today-alerts"' in html
        assert 'id="bot-alerts-panel"' in html
        assert 'id="chart-grid"' in html
        assert 'id="chart-add-btn"' in html
        assert 'id="dashboard-hero"' in html
        assert 'id="dashboard-hero-title"' in html

    def test_today_alerts_is_left_of_bot_alerts(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        today_pos = html.index('id="today-alerts"')
        bot_pos = html.index('id="bot-alerts-panel"')
        assert today_pos < bot_pos

    def test_no_today_market_signals_title(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "Today's market signals" not in html

    def test_no_standalone_bot_not_running_box(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "Bot not running" not in html

    def test_dashboard_js_has_refresh_dashboard_hero(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "async function refreshDashboardHero" in js
        assert "/api/dashboard/hero" in js

    def test_dashboard_css_has_hero_styles(self) -> None:
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert ".dashboard-hero" in css or "#dashboard-hero" in css
        assert ".alert-token" in css
        assert ".chart-grid" in css or "#chart-grid" in css
        assert ".navbar-status-pill" in css

    def test_no_innerHTML_in_app_js(self) -> None:
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "innerHTML" not in js

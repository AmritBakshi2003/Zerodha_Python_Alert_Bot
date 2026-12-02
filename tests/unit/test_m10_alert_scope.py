"""M10: active-chart alert visibility and source+symbol alert scope.

Failing-first coverage for O1 (page-relative ``latest``), O6 (the chart queried
the raw source while the worker stored under the resolved lane) and O7 (alerts
were opt-in per source, never per source+symbol). All five failed on the base
commit and pass after the M10 fix.

Everything here is offline: a temporary SQLite store, an injected clock and no
background worker thread.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from kite_alerts.core.clock import IST
from kite_alerts.core.models import Side
from kite_alerts.ui.alert_worker import SourceAlertWorker
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.multi_source_alerts import SourceAlert
from unit.ui_support import BASE_URL, DashboardClient


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz=IST).replace(second=0, microsecond=0)


def _record(
    context: object, source: str, symbol: str, ts: pd.Timestamp, side: Side = Side.BUY
) -> None:
    store = context.ui_alert_store  # type: ignore[attr-defined]
    assert store is not None
    store.record(
        SourceAlert(
            source_id=source,
            symbol=symbol,
            side=side,
            ts=ts,
            price=101.0,
            reasons=("EMA fast crossed above slow",),
            rules_used=("ema_cross",),
            rules_available=3,
        )
    )


@pytest.fixture
def quiet_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """No background thread: every step in these tests is explicit."""
    monkeypatch.setattr(SourceAlertWorker, "start", lambda self: None)


class TestO1LatestAcrossPages:
    def test_latest_is_the_newest_row_not_the_first_row_of_the_page(self, tmp_path: Path) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        # Enable the pair so Market signals scope includes these alerts
        context.enable_alert_pair("crypto_showcase", "BTC")
        context.enable_alert_pair("crypto_showcase", "ETH")
        context.enable_alert_pair("crypto_showcase", "SOL")
        now = _now()
        _record(context, "crypto_showcase", "BTC", now)
        _record(context, "crypto_showcase", "ETH", now + pd.Timedelta(minutes=1))
        _record(context, "crypto_showcase", "SOL", now + pd.Timedelta(minutes=2))

        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            payload = client.get("/api/ui-alerts/today", params={"limit": 1, "offset": 1}).json()

        assert payload["total"] == 3
        assert len(payload["items"]) == 1
        assert payload["items"][0]["symbol"] == "ETH"
        assert payload["latest"]["symbol"] == "SOL", "latest must not be page-relative"


class TestO6ActiveChartVisibility:
    def test_fallback_source_finds_alerts_stored_under_the_resolved_lane(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        # nse_live is served by nse_delayed when the Upstox token is absent.
        monkeypatch.setattr(
            context,
            "resolve_alert_source",
            lambda source: "nse_delayed" if source == "nse_live" else source,
        )
        _record(context, "nse_delayed", "NSE:TEST", _now())

        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            payload = client.get(
                "/api/chart/alerts", params={"source": "nse_live", "symbol": "NSE:TEST"}
            ).json()

        assert payload["resolved"] == "nse_delayed"
        assert len(payload["alerts"]) == 1
        assert payload["alerts"][0]["source"] == "nse_delayed"


class TestO7SourceSymbolScope:
    def test_symbol_scoped_enable_fetches_only_that_symbol(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        seen: list[tuple[str, str]] = []

        def candles(source: str, symbol: str, *, interval: int, limit: int) -> dict[str, object]:
            seen.append((source, symbol))
            return {"candles": []}

        monkeypatch.setattr(context.chart, "candles", candles)

        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            response = client.post(
                "/api/alerts/sources",
                json={"source": "crypto_showcase", "symbol": "BTC", "enabled": True},
            )
        assert response.status_code == 200, response.text
        assert response.json()["pairs"] == ["crypto_showcase:BTC"]

        assert context.source_alert_worker is not None
        context.source_alert_worker.step()
        assert seen == [("crypto_showcase", "BTC")], "no other crypto symbol may be evaluated"

    def test_feeds_show_only_opted_in_pairs(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        monkeypatch.setattr(context.chart, "candles", lambda *a, **k: {"candles": []})
        now = _now()
        _record(context, "crypto_showcase", "BTC", now)
        _record(context, "crypto_showcase", "ETH", now + pd.Timedelta(minutes=1))

        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            assert (
                client.post(
                    "/api/alerts/sources",
                    json={"source": "crypto_showcase", "symbol": "BTC", "enabled": True},
                ).status_code
                == 200
            )
            today = client.get("/api/ui-alerts/today").json()
            history = client.get("/api/alerts/history", params={"source": "crypto_showcase"}).json()
            labelled = client.get("/api/ui-alerts").json()

        assert [row["symbol"] for row in today["items"]] == ["BTC"]
        assert [row["symbol"] for row in history["items"]] == ["BTC"]
        assert [row["symbol"] for row in labelled["items"]] == ["BTC"]

    def test_watchlist_add_and_remove_leave_the_alert_scope_alone(
        self, tmp_path: Path, quiet_worker: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Watching a chart is not consent to alert on it.

        The watchlist routes used to opt the pair in on add and out on remove,
        so a chart added for convenience silently joined the labelled alert
        lane. Only the chart's alert button may change alert pairs.
        """
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        monkeypatch.setattr(context.chart, "candles", lambda *a, **k: {"candles": []})
        add = {"source": "nse_delayed", "symbol": "NSE:INFY"}

        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            added = client.post("/api/chart/watchlist", json=add)
            assert added.status_code == 200, added.text
            assert client.get("/api/alerts/sources").json()["pairs"] == []
            removed = client.request("DELETE", "/api/chart/watchlist", json=add)
            assert removed.status_code == 200, removed.text
            assert client.get("/api/alerts/sources").json()["pairs"] == []

            # An explicit opt-in must survive a watchlist add/remove.
            context.enable_alert_pair("nse_delayed", "NSE:INFY")
            assert client.get("/api/alerts/sources").json()["pairs"] == ["nse_delayed:NSE:INFY"]
            client.post("/api/chart/watchlist", json=add)
            client.request("DELETE", "/api/chart/watchlist", json=add)
            assert client.get("/api/alerts/sources").json()["pairs"] == ["nse_delayed:NSE:INFY"]

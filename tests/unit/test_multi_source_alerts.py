"""Multi-source, labelled informational alerts (P7).

Failing-first: the modules under test do not exist on `main` yet.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from kite_alerts.core.models import Alert, Side
from kite_alerts.ui.multi_source_alerts import (
    SOURCE_PROFILES,
    SourceAlert,
    enabled_sources,
    evaluate_frame,
    notify_sources,
)
from kite_alerts.ui.multi_source_store import SOURCE_ALERT_RETENTION_DAYS, MultiSourceAlertStore


def _frame(n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2026-11-29 09:15", periods=n, freq="min", tz="Asia/Kolkata")
    return pd.DataFrame(
        {
            "open": range(100, 100 + n),
            "high": range(101, 101 + n),
            "low": range(99, 99 + n),
            "close": range(100, 100 + n),
            "volume": [1000] * n,
            "oi": [0] * n,
        },
        index=idx,
    )


def _alert() -> Alert:
    return Alert(
        symbol="NSE:TEST",
        side=Side.BUY,
        ts=pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata"),
        price=101.0,
        reasons=("EMA fast crossed above slow",),
        rules_used=("ema_cross", "rsi_zone"),
        rules_available=3,
    )


class TestSourceProfiles:
    def test_profiles_are_labelled_and_opt_in(self) -> None:
        expected = {
            "kite_live",
            "nse_delayed",
            "crypto_showcase",
            "nse_model",
            "crypto_model",
        }
        assert expected <= set(SOURCE_PROFILES)
        assert SOURCE_PROFILES["nse_model"].badge == "DELAYED-MODEL"
        assert SOURCE_PROFILES["crypto_model"].badge == "SHOWCASE-MODEL"
        assert SOURCE_PROFILES["kite_live"].badge == "LIVE"
        assert SOURCE_PROFILES["nse_delayed"].badge == "DELAYED"
        assert SOURCE_PROFILES["crypto_showcase"].badge == "SHOWCASE"
        assert "NSE" in SOURCE_PROFILES["nse_delayed"].market
        assert (
            "24" in SOURCE_PROFILES["crypto_showcase"].market
            or "Crypto" in SOURCE_PROFILES["crypto_showcase"].market
        )

    def test_crypto_has_no_orb_or_oi_and_delayed_has_no_oi(self) -> None:
        assert "orb" not in SOURCE_PROFILES["crypto_showcase"].rule_ids
        assert "oi" not in SOURCE_PROFILES["crypto_showcase"].rule_ids
        assert "oi" not in SOURCE_PROFILES["nse_delayed"].rule_ids
        assert set(SOURCE_PROFILES["kite_live"].rule_ids) == {
            "ema_cross",
            "rsi_zone",
            "macd",
            "orb",
            "oi",
        }

    def test_activation_and_notification_lists_come_only_from_explicit_env(self) -> None:
        assert enabled_sources({}) == ()
        assert enabled_sources({"VERCEL": "1"}) == ()
        assert enabled_sources({"KITE_ALERTS_ALERT_SOURCES": "nse_delayed, crypto_showcase"}) == (
            "nse_delayed",
            "crypto_showcase",
        )
        assert notify_sources({}) == ()
        assert notify_sources({"KITE_ALERTS_NOTIFY_SOURCES": "nse_delayed"}) == ("nse_delayed",)


class TestSourceAlert:
    def test_evaluation_is_labelled_with_source_and_market(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import kite_alerts.ui.multi_source_alerts as mod

        monkeypatch.setattr(
            mod,
            "evaluate",
            lambda symbol, *a, **k: Alert(
                symbol=symbol,
                side=Side.BUY,
                ts=pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata"),
                price=101.0,
                reasons=("EMA fast crossed above slow",),
                rules_used=("ema_cross", "rsi_zone"),
                rules_available=3,
            ),
        )
        alert = evaluate_frame("crypto_showcase", "BTCUSD", _frame())
        assert alert is not None
        assert isinstance(alert, SourceAlert)
        assert alert.badge == "SHOWCASE"
        assert alert.source_id == "crypto_showcase"
        assert alert.market
        assert alert.symbol == "BTCUSD"
        assert alert.side is Side.BUY
        assert "crypto_showcase|" in alert.dedup_key
        assert alert.day == "2026-11-29"
        row = alert.as_dict()
        assert row["badge"] == "SHOWCASE"
        assert row["source"] == "crypto_showcase"

    def test_delayed_source_uses_nse_badge(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import kite_alerts.ui.multi_source_alerts as mod

        monkeypatch.setattr(mod, "evaluate", lambda *a, **k: _alert())
        alert = evaluate_frame("nse_delayed", "NSE:TEST", _frame())
        assert alert is not None
        assert alert.badge == "DELAYED"


class TestMultiSourceStore:
    def test_source_scoped_dedup_and_filters(self, tmp_path: Path) -> None:
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        a = _alert()
        delayed = SourceAlert.from_alert(a, "nse_delayed")
        crypto = SourceAlert.from_alert(a, "crypto_showcase")
        assert store.record(delayed) is True
        assert store.record(delayed) is False  # same source/side/ts is a duplicate
        assert store.record(crypto) is True  # other source is independent

        all_rows = store.recent(limit=10)
        assert len(all_rows) == 2
        assert {row["source"] for row in all_rows} == {"nse_delayed", "crypto_showcase"}
        assert all(row["badge"] for row in all_rows)
        assert all(row["market"] for row in all_rows)
        assert len(store.recent(limit=10, source="nse_delayed")) == 1
        assert len(store.chart_alerts("nse_delayed", "NSE:TEST")) == 1

    def test_today_context_prioritises_latest(self, tmp_path: Path) -> None:
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        from kite_alerts.core.clock import IST

        base = _alert()
        today_stamp = pd.Timestamp.now(tz=IST).replace(hour=10, minute=0, second=0, microsecond=0)
        for minute, side in ((1, Side.BUY), (2, Side.SELL), (3, Side.BUY)):
            alert = Alert(
                symbol=base.symbol,
                side=side,
                ts=today_stamp + dt.timedelta(minutes=minute),
                price=100 + minute,
                reasons=(f"reason {minute}",),
            )
            assert store.record(SourceAlert.from_alert(alert, "nse_delayed")) is True
        today = store.today(limit=2)
        assert [row["ts"] for row in today] == sorted((row["ts"] for row in today), reverse=True)
        assert len(today) == 2

    def test_every_profile_labels_alerts_for_every_symbol_type(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import kite_alerts.ui.multi_source_alerts as mod

        seen: list[tuple[str, int, bool]] = []

        def fake_evaluate(symbol: str, frame: pd.DataFrame, params, *, session=None):
            seen.append((symbol, params.min_agree, params.oi_enabled))
            return Alert(
                symbol=symbol,
                side=Side.BUY,
                ts=pd.Timestamp("2026-11-29 10:00", tz="Asia/Kolkata"),
                price=101.0,
                reasons=("EMA fast crossed above slow",),
                rules_used=("ema_cross",),
                rules_available=3,
            )

        monkeypatch.setattr(mod, "evaluate", fake_evaluate)
        symbols = ("NSE:TEST", "NSE:NIFTY 50", "NSE:NIFTY-FUT", "BTC", "EURINR", "JPYINR")
        for source_id, profile in SOURCE_PROFILES.items():
            for symbol in symbols:
                alert = evaluate_frame(source_id, symbol, _frame())
                assert alert is not None
                assert alert.source_id == source_id
                assert alert.badge == profile.badge
                assert alert.market == profile.market
                assert alert.symbol == symbol
                assert source_id in alert.dedup_key
                assert alert.day == "2026-11-29"
        assert len(seen) == len(SOURCE_PROFILES) * len(symbols)
        profiles = list(SOURCE_PROFILES.values())
        for index, (_symbol, agree, oi) in enumerate(seen):
            profile = profiles[index // len(symbols)]
            assert agree == profile.min_agree
            assert oi == ("oi" in profile.rule_ids)

    def test_history_keeps_only_the_two_day_window(self, tmp_path: Path) -> None:
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        base = _alert()
        for days in (0, 1, 2, 8):
            alert = Alert(
                symbol=base.symbol,
                side=Side.BUY,
                ts=base.ts - dt.timedelta(days=days),
                price=100,
            )
            store.record(SourceAlert.from_alert(alert, "nse_delayed"))
        removed = store.prune(days=SOURCE_ALERT_RETENTION_DAYS, now=base.ts)
        assert removed == 2
        rows = store.recent(limit=10)
        assert len(rows) == 2
        assert all(
            row["day"] != (base.ts - dt.timedelta(days=2)).strftime("%Y-%m-%d") for row in rows
        )

    def test_default_retention_is_the_two_day_window(self, tmp_path: Path) -> None:
        store = MultiSourceAlertStore(tmp_path / "ui_alerts.db")
        base = _alert()
        for days in (0, 1, 2):
            alert = Alert(
                symbol=base.symbol,
                side=Side.BUY,
                ts=base.ts - dt.timedelta(days=days),
                price=100,
            )
            store.record(SourceAlert.from_alert(alert, "nse_delayed"))
        removed = store.prune(now=base.ts)
        assert removed == 1
        assert len(store.recent(limit=10)) == 2

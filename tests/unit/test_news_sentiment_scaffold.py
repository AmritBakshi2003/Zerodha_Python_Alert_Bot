"""Phase 6: ``news_sentiment`` is scaffolded, not wired in.

The rule exists so a later phase can implement it without reshaping the rule
registry, but it must never vote, never appear in a profile and never change the
evaluator's behaviour. Its settings default to disabled and are read from the
environment only so the names are reserved now.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import kite_alerts
from kite_alerts.config.defaults import CANONICAL_RULE_ORDER, RULE_IDS
from kite_alerts.config.settings import StrategyParams, load_settings
from kite_alerts.core.calendar import SessionWindow
from kite_alerts.strategy.base import RuleContext, build_default_registry
from kite_alerts.strategy.rules import RULES, NewsSentimentRule
from kite_alerts.ui.multi_source_alerts import SOURCE_PROFILES


def _context() -> RuleContext:
    idx = pd.date_range("2026-11-30 09:15", periods=60, freq="min", tz="Asia/Kolkata")
    close = np.linspace(100.0, 110.0, 60)
    frame = pd.DataFrame(
        {
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.full(60, 1000.0),
        },
        index=idx,
    )
    return RuleContext(
        symbol="NSE:TEST", frame=frame, params=StrategyParams(), session=SessionWindow()
    )


class TestNewsSentimentRule:
    def test_identity_is_reserved(self) -> None:
        rule = NewsSentimentRule()
        assert rule.id == "news_sentiment"
        assert rule.label
        assert rule.requires_oi is False

    def test_it_never_votes(self) -> None:
        assert NewsSentimentRule().evaluate(_context()) is None

    def test_it_never_votes_on_an_empty_or_short_frame(self) -> None:
        rule = NewsSentimentRule()
        ctx = _context()
        for frame in (pd.DataFrame(), ctx.frame.iloc[:2]):
            empty = RuleContext(
                symbol=ctx.symbol, frame=frame, params=ctx.params, session=ctx.session
            )
            assert rule.evaluate(empty) is None


class TestCanonicalOrder:
    def test_news_sentiment_is_in_the_canonical_order_after_the_live_rules(self) -> None:
        assert CANONICAL_RULE_ORDER[-1] == "news_sentiment"
        assert CANONICAL_RULE_ORDER[: len(RULE_IDS)] == RULE_IDS

    def test_the_evaluable_ids_stay_unchanged(self) -> None:
        assert "news_sentiment" not in RULE_IDS
        assert RULE_IDS == ("ema_cross", "rsi_zone", "macd", "orb", "oi")

    def test_the_default_registry_is_unchanged(self) -> None:
        registry = build_default_registry()
        assert registry.ids == RULE_IDS
        assert "news_sentiment" not in registry
        assert [rule.id for rule in RULES] == list(RULE_IDS)


class TestNoWiring:
    def test_no_alert_profile_uses_the_rule(self) -> None:
        for profile in SOURCE_PROFILES.values():
            assert "news_sentiment" not in profile.rule_ids

    def test_the_rule_is_not_evaluated_even_when_the_flag_is_on(self) -> None:
        settings = load_settings(None, environ={"KITE_ALERTS_NEWS_SENTIMENT_ENABLED": "true"})
        assert settings.news_sentiment_enabled is True
        enabled = build_default_registry().enabled(settings.params)
        assert "news_sentiment" not in {rule.id for rule, _ in enabled}


class TestDisabledSettings:
    def test_defaults_are_off(self) -> None:
        settings = load_settings(None, environ={})
        assert settings.news_sentiment_enabled is False
        assert settings.news_sentiment_lookback_hours == 24
        assert settings.news_sentiment_min_score == 0.5
        assert settings.news_sentiment_weight == 1.0

    def test_the_env_can_reserve_tuned_values(self) -> None:
        settings = load_settings(
            None,
            environ={
                "KITE_ALERTS_NEWS_SENTIMENT_ENABLED": "true",
                "KITE_ALERTS_NEWS_SENTIMENT_LOOKBACK_HOURS": "48",
                "KITE_ALERTS_NEWS_SENTIMENT_MIN_SCORE": "0.75",
                "KITE_ALERTS_NEWS_SENTIMENT_WEIGHT": "2.5",
            },
        )
        assert settings.news_sentiment_enabled is True
        assert settings.news_sentiment_lookback_hours == 48
        assert settings.news_sentiment_min_score == 0.75
        assert settings.news_sentiment_weight == 2.5

    def test_env_example_documents_the_scaffold(self) -> None:
        example = Path(kite_alerts.__file__).resolve().parents[2] / ".env.example"
        text = example.read_text(encoding="utf-8")
        assert "KITE_ALERTS_NEWS_SENTIMENT_ENABLED=false" in text
        assert "KITE_ALERTS_NEWS_SENTIMENT_LOOKBACK_HOURS=24" in text
        assert "KITE_ALERTS_NEWS_SENTIMENT_MIN_SCORE=0.5" in text
        assert "KITE_ALERTS_NEWS_SENTIMENT_WEIGHT=1.0" in text

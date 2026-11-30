"""The five built-in rules, in the order their reasons appear in an alert."""

from __future__ import annotations

from .ema_cross import EmaCrossRule
from .macd_cross import MacdCrossRule
from .news_sentiment import NewsSentimentRule
from .oi import OpenInterestRule
from .orb import OpeningRangeRule
from .rsi_zone import RsiZoneRule

#: Registry order == alert reason-text order (must match config.defaults.RULE_IDS).
#: ``NewsSentimentRule`` is intentionally absent: it is scaffolded (Phase 6) and
#: must not vote until a later phase implements and wires it.
RULES = (
    EmaCrossRule(),
    RsiZoneRule(),
    MacdCrossRule(),
    OpeningRangeRule(),
    OpenInterestRule(),
)

__all__ = [
    "RULES",
    "EmaCrossRule",
    "MacdCrossRule",
    "NewsSentimentRule",
    "OpenInterestRule",
    "OpeningRangeRule",
    "RsiZoneRule",
]

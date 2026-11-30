"""News-sentiment rule scaffold (Phase 6, deliberately inert).

This rule exists so a later phase can implement news sentiment without reshaping
the rule registry, the settings model or the evaluator. Until then it must not
vote, must not be registered in ``RULES``, must not appear in any source profile
and must not change evaluation. It returns ``None`` ("cannot be evaluated") for
every frame, which the evaluator already treats as "excluded from the cap".

The reserved settings (``KITE_ALERTS_NEWS_SENTIMENT_*``) default to disabled; the
flag being on changes nothing until the rule is actually implemented and wired.
"""

from __future__ import annotations

from ...core.models import RuleVote
from ..base import RuleContext


class NewsSentimentRule:
    """Placeholder rule: always unavailable, never votes."""

    id = "news_sentiment"
    label = "News sentiment"
    requires_oi = False

    def evaluate(self, ctx: RuleContext) -> RuleVote | None:
        """Return ``None`` unconditionally: this rule is scaffolded, not wired."""
        return None

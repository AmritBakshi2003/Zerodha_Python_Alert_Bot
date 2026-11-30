"""A5: conflict policy is opt-in; default unanimous semantics are unchanged."""

from __future__ import annotations

import pandas as pd

from kite_alerts.config.settings import StrategyParams
from kite_alerts.strategy.evaluator import evaluate


def _mixed_frame() -> pd.DataFrame:
    # A dip and partial recovery: two rules vote BUY, one votes SELL.
    n = 80
    close = [100 + 0.1 * i for i in range(50)] + [105 - 20 + i * (8 / 29) for i in range(30)]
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


def test_default_is_unanimous() -> None:
    assert StrategyParams().conflict_policy == "unanimous"


def test_unanimous_blocks_a_mixed_vote() -> None:
    params = StrategyParams(min_agree=2)
    result = evaluate("NSE:TEST", _mixed_frame(), params, detail=True)
    assert result.bull_score > 0
    assert result.bear_score > 0
    assert result.alert is None


def test_majority_allows_a_strictly_leading_side() -> None:
    params = StrategyParams(min_agree=2, conflict_policy="majority")
    result = evaluate("NSE:TEST", _mixed_frame(), params, detail=True)
    assert result.alert is not None
    assert result.alert.side.value == "BUY"

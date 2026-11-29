"""Plain-language sentiment from headline keywords (deterministic, offline)."""

from __future__ import annotations

BULLISH = (
    "rally",
    "surge",
    "jump",
    "gain",
    "beat",
    "upgrade",
    "record",
    "rise",
    "rises",
    "uptrend",
    "strong",
    "growth",
    "profit",
    "approval",
    "breakout",
    "outperform",
)
BEARISH = (
    "plunge",
    "fall",
    "falls",
    "slump",
    "drop",
    "miss",
    "downgrade",
    "loss",
    "warn",
    "warning",
    "crash",
    "selloff",
    "decline",
    "weak",
    "risk",
    "delay",
    "probe",
    "downgrade",
)


def sentiment_of(text: str) -> str:
    """Return BULLISH / BEARISH / NEUTRAL from a headline."""
    words = set(str(text or "").lower().replace(",", " ").replace(".", " ").split())
    bull = len(words & set(BULLISH))
    bear = len(words & set(BEARISH))
    if bull > bear:
        return "BULLISH"
    if bear > bull:
        return "BEARISH"
    return "NEUTRAL"

"""Source-tier credibility and cross-source corroboration."""

from __future__ import annotations

#: Tier -> (badge, base score)
_TIERS: dict[int, tuple[str, int]] = {
    1: ("VERIFIED", 90),
    2: ("MEDIUM", 60),
    3: ("LOW", 35),
}


def trust_for(tier: int, *, corroboration: int = 0) -> tuple[str, int]:
    """Return (badge, 1-100 score); corroboration from other sources adds credit."""
    badge, base = _TIERS.get(int(tier), _TIERS[3])
    score = min(100, base + max(0, int(corroboration)) * 10)
    if score >= 90:
        badge = "VERIFIED"
    elif score >= 60:
        badge = "MEDIUM"
    return badge, score

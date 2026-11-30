"""News window: only the current calendar month (1st IST → now)."""

from __future__ import annotations

import pandas as pd

from ..core.clock import IST, to_ist_ts


def month_start(now: str | pd.Timestamp | None = None) -> str:
    """First day of the current IST month as YYYY-MM-DD."""
    moment = to_ist_ts(pd.Timestamp(now)) if now is not None else pd.Timestamp.now(tz=IST)
    return f"{moment.year:04d}-{moment.month:02d}-01"


def within_month(published_at: str, now: str | pd.Timestamp | None = None) -> bool:
    """True when a news item is inside the current calendar month window."""
    return str(published_at or "")[:10] >= month_start(now)

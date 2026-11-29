"""Source-labelled, informational alerts for the chart and history surfaces.

This is deliberately separate from the bot's ``Engine``/``NotifierHub``:
delayed, crypto and simulated data only produce **display-only** alerts, and
never a notification unless the owner explicitly opts a source in via
``KITE_ALERTS_NOTIFY_SOURCES``. Every alert carries its source badge and market
so no surface can mistake a delayed or crypto signal for a live Kite alert.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from ..config.defaults import RULE_IDS
from ..config.settings import RuleSettings, StrategyParams
from ..core.calendar import SessionWindow
from ..core.clock import to_ist_ts
from ..core.models import Alert, Side
from ..prediction.profiles import PREDICTION_PROFILES, enabled_prediction_profiles
from .evaluator_bridge import evaluate  # injected for tests; see module

SOURCE_ENV = "KITE_ALERTS_ALERT_SOURCES"
NOTIFY_ENV = "KITE_ALERTS_NOTIFY_SOURCES"


@dataclass(frozen=True, slots=True)
class AlertSourceProfile:
    """Signal policy for one data source — labels are contractual."""

    source_id: str
    label: str
    badge: str
    market: str
    rule_ids: tuple[str, ...]
    min_agree: int


SOURCE_PROFILES: dict[str, AlertSourceProfile] = {
    "kite_live": AlertSourceProfile(
        source_id="kite_live",
        label="Kite live",
        badge="LIVE",
        market="NSE / Kite Connect",
        rule_ids=("ema_cross", "rsi_zone", "macd", "orb", "oi"),
        min_agree=4,
    ),
    "nse_live": AlertSourceProfile(
        source_id="nse_live",
        label="NSE live (Upstox)",
        badge="LIVE",
        market="NSE / BSE (Upstox, live)",
        rule_ids=("ema_cross", "rsi_zone", "macd", "orb", "oi"),
        min_agree=3,
    ),
    "nse_delayed": AlertSourceProfile(
        source_id="nse_delayed",
        label="Delayed NSE",
        badge="DELAYED",
        market="NSE (delayed, unofficial)",
        rule_ids=("ema_cross", "rsi_zone", "macd", "orb"),
        min_agree=3,
    ),
    "crypto_showcase": AlertSourceProfile(
        source_id="crypto_showcase",
        label="Crypto showcase",
        badge="SHOWCASE",
        market="Crypto (Binance, 24x7)",
        rule_ids=("ema_cross", "rsi_zone", "macd"),
        min_agree=2,
    ),
    "forex": AlertSourceProfile(
        source_id="forex",
        label="Forex (INR pairs)",
        badge="LIVE",
        market="Forex (USD/EUR/JPY/GBP vs INR, 24x5)",
        rule_ids=("ema_cross", "rsi_zone", "macd"),
        min_agree=2,
    ),
    # A3: opt-in prediction lanes. They reuse the same audited voting engine on
    # already-cached candles; they are display-only heuristic signals, never a
    # trained model or an external notification unless explicitly opted in.
    "nse_model": AlertSourceProfile(
        source_id="nse_model",
        label="NSE model signals",
        badge="DELAYED-MODEL",
        market="NSE (delayed, model heuristic)",
        rule_ids=("ema_cross", "rsi_zone", "macd"),
        min_agree=2,
    ),
    "crypto_model": AlertSourceProfile(
        source_id="crypto_model",
        label="Crypto model signals",
        badge="SHOWCASE-MODEL",
        market="Crypto (public OHLC, model heuristic)",
        rule_ids=("ema_cross", "rsi_zone", "macd"),
        min_agree=2,
    ),
    "nse_model": AlertSourceProfile(
        source_id="nse_model",
        label="NSE model signals",
        badge="DELAYED-MODEL",
        market="NSE (advisory model, delayed)",
        rule_ids=(),
        min_agree=1,
    ),
    "crypto_model": AlertSourceProfile(
        source_id="crypto_model",
        label="Crypto model signals",
        badge="SHOWCASE-MODEL",
        market="Crypto (advisory model, 24x7)",
        rule_ids=(),
        min_agree=1,
    ),
}

#: Prediction source id -> chart source whose cached candles it evaluates.
MODEL_FEED = {"nse_model": "nse_delayed", "crypto_model": "crypto_showcase"}


def _csv_env(name: str, environ: Mapping[str, str] | None) -> tuple[str, ...]:
    env = os.environ if environ is None else environ
    return tuple(
        item
        for raw in str(env.get(name, "") or "").split(",")
        if (item := raw.strip()) in SOURCE_PROFILES
    )


def _csv_setting(value: str, valid: dict[str, AlertSourceProfile]) -> tuple[str, ...]:
    return tuple(item for raw in str(value or "").split(",") if (item := raw.strip()) in valid)


def enabled_sources(
    environ: Mapping[str, str] | None = None,
    *,
    settings: Any = None,
) -> tuple[str, ...]:
    """Sources the owner explicitly activated; platform vars never activate any.

    A loaded ``Settings`` object is preferred so values saved in ``.env`` work
    locally; the environment remains the source of truth on a hosted deploy.
    """
    if settings is not None and str(getattr(settings, "alert_sources", "") or "").strip():
        sources = _csv_setting(settings.alert_sources, SOURCE_PROFILES)
    else:
        sources = _csv_env(SOURCE_ENV, environ)
    # A prediction profile flag alone activates its labelled signal lane; no
    # second worker, store or poll loop is introduced. A saved Settings value
    # takes precedence over the process environment, as with the other flags.
    configured = getattr(settings, "prediction_profiles", "") if settings is not None else ""
    if str(configured or "").strip():
        enabled_profiles = tuple(
            item
            for raw in str(configured).split(",")
            if (item := raw.strip()) in PREDICTION_PROFILES
        )
    else:
        enabled_profiles = enabled_prediction_profiles(environ=environ)
    for profile in enabled_profiles:
        if profile in SOURCE_PROFILES and profile not in sources:
            sources += (profile,)
    return sources


def notify_sources(
    environ: Mapping[str, str] | None = None,
    *,
    settings: Any = None,
) -> tuple[str, ...]:
    """Sources whose alerts may surface as in-app notifications (still no external send)."""
    if settings is not None and str(getattr(settings, "notify_sources", "") or "").strip():
        return _csv_setting(settings.notify_sources, SOURCE_PROFILES)
    return _csv_env(NOTIFY_ENV, environ)


@dataclass(frozen=True, slots=True)
class SourceAlert:
    """One labelled informational alert, safe to store and render."""

    source_id: str
    symbol: str
    side: Side
    ts: pd.Timestamp
    price: float
    reasons: tuple[str, ...]
    rules_used: tuple[str, ...]
    rules_available: int
    #: When set, this overrides the profile badge for this row. The forex source
    #: uses it so a delayed rate can never be persisted or rendered as LIVE.
    badge_override: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ts", to_ist_ts(self.ts))
        object.__setattr__(self, "reasons", tuple(self.reasons))
        object.__setattr__(self, "rules_used", tuple(self.rules_used))

    @property
    def profile(self) -> AlertSourceProfile:
        return SOURCE_PROFILES[self.source_id]

    @property
    def badge(self) -> str:
        return self.badge_override or self.profile.badge

    @property
    def market(self) -> str:
        return self.profile.market

    @property
    def day(self) -> str:
        return str(self.ts.strftime("%Y-%m-%d"))

    @property
    def dedup_key(self) -> str:
        return f"{self.source_id}|{self.symbol}|{self.side.value}|{self.ts.isoformat()}"

    @classmethod
    def from_alert(cls, alert: Alert, source_id: str, *, badge: str | None = None) -> SourceAlert:
        return cls(
            source_id=source_id,
            symbol=alert.symbol,
            side=alert.side,
            ts=alert.ts,
            price=alert.price,
            reasons=alert.reasons,
            rules_used=alert.rules_used,
            rules_available=alert.rules_available,
            badge_override=badge,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source_id,
            "badge": self.badge,
            "market": self.market,
            "symbol": self.symbol,
            "side": self.side.value,
            "ts": self.ts.isoformat(),
            "day": self.day,
            "price": float(self.price),
            "reasons": list(self.reasons),
            "rules_used": list(self.rules_used),
            "rules_available": self.rules_available,
            "dedup_key": self.dedup_key,
            "message": (
                f"{self.side.icon} {self.side.value} {self.symbol} @ {self.price:.2f} "
                f"[{self.ts.strftime('%H:%M')}] — {'; '.join(self.reasons)}"
            ),
        }


def profile_params(
    profile: AlertSourceProfile, base: StrategyParams | None = None
) -> StrategyParams:
    """Apply a source profile without touching the evaluator's rule semantics."""
    params = base or StrategyParams()
    rules = {rule_id: RuleSettings(enabled=rule_id in profile.rule_ids) for rule_id in RULE_IDS}
    return params.model_copy(
        update={
            "rules": rules,
            "min_agree": profile.min_agree,
            "oi_enabled": "oi" in profile.rule_ids,
        }
    )


def evaluate_frame(
    source_id: str,
    symbol: str,
    frame: pd.DataFrame,
    *,
    params: StrategyParams | None = None,
    session: SessionWindow | None = None,
    badge: str | None = None,
) -> SourceAlert | None:
    """Evaluate a closed-candle frame with the source's policy; label the result.

    ``badge`` lets a source whose honesty label changes at runtime (forex goes
    from LIVE to DELAYED when its rate ages) stamp the row with the label that
    was true at evaluation time.
    """
    profile = SOURCE_PROFILES[source_id]
    alert = evaluate(
        symbol,
        frame,
        profile_params(profile, params),
        session=session or SessionWindow(),
    )
    return SourceAlert.from_alert(alert, source_id, badge=badge) if alert is not None else None

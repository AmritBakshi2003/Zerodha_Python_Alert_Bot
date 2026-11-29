"""Metadata and opt-in switches for the future prediction signal profiles.

The libraries are recorded here so the research and its constraints are
testable before any model code is added. All of them are open source; the
crypto data adapter is used for public OHLC reads only.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

PREDICTION_ENV = "KITE_ALERTS_PREDICTION_PROFILES"


@dataclass(frozen=True, slots=True)
class PredictionProfile:
    """A display-only prediction signal source, labelled for the UI."""

    source_id: str
    label: str
    badge: str
    market: str
    libraries: tuple[str, ...]
    execution: bool = False


PREDICTION_PROFILES: dict[str, PredictionProfile] = {
    "nse_model": PredictionProfile(
        source_id="nse_model",
        label="NSE model signals",
        badge="DELAYED-MODEL",
        market="NSE (delayed, unofficial)",
        libraries=("pandas-ta", "yfinance", "skforecast"),
    ),
    "crypto_model": PredictionProfile(
        source_id="crypto_model",
        label="Crypto model signals",
        badge="SHOWCASE-MODEL",
        market="Crypto (public OHLC, 24x7)",
        libraries=("ccxt", "NeuralForecast", "freqtrade (strategy reference only)"),
    ),
}


def enabled_prediction_profiles(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Profiles the owner explicitly activated; nothing by default."""
    env = os.environ if environ is None else environ
    return tuple(
        item
        for raw in str(env.get(PREDICTION_ENV, "") or "").split(",")
        if (item := raw.strip()) in PREDICTION_PROFILES
    )

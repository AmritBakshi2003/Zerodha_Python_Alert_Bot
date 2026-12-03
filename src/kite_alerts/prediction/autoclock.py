"""P19.4: Hardware-Aware Auto-Overclock Controller (psutil).

Three dynamic compute profiles:

- **Eco / Battery Mode:** Triggered on battery power or high CPU (> 75%).
  Scans top 10 watchlist symbols every 120s with 60 trees and stricter
  confidence gates.

- **Sweet Spot (Balanced Default):** Triggered when plugged in under normal
  load. Scans top 25 symbols every 45s with 100 calibrated trees + 100-path
  ATR simulations.

- **Overclock Mode (Max Precision):** Triggered when plugged in with low CPU
  (< 40%) and > 4 GB free RAM (or via a manual UI toggle). Scans 60+ symbols
  every 15s with 180 trees and 500-path Monte Carlo volatility simulations.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ComputeProfile:
    """Hardware-aware compute profile for the prediction engine."""

    name: str
    scan_interval_seconds: int
    max_symbols: int
    n_trees: int
    confidence_threshold: float
    monte_carlo_paths: int


# Predefined profiles
ECO_PROFILE = ComputeProfile(
    name="eco",
    scan_interval_seconds=120,
    max_symbols=10,
    n_trees=60,
    confidence_threshold=0.7,
    monte_carlo_paths=60,
)

SWEET_SPOT_PROFILE = ComputeProfile(
    name="sweet_spot",
    scan_interval_seconds=45,
    max_symbols=25,
    n_trees=100,
    confidence_threshold=0.6,
    monte_carlo_paths=100,
)

OVERCLOCK_PROFILE = ComputeProfile(
    name="overclock",
    scan_interval_seconds=15,
    max_symbols=60,
    n_trees=180,
    confidence_threshold=0.5,
    monte_carlo_paths=500,
)


def compute_compute_profile(
    cpu_percent: float,
    battery_percent: float,
    is_plugged_in: bool,
    memory_gb: float,
    manual_override: str | None = None,
) -> ComputeProfile:
    """Determine the compute profile based on hardware conditions.

    Args:
        cpu_percent: CPU usage percentage (0-100).
        battery_percent: Battery charge percentage (0-100).
        is_plugged_in: Whether the device is plugged into AC power.
        memory_gb: Available system memory in GB.
        manual_override: Manual override mode ("eco", "sweet_spot", "overclock",
            or None for automatic).

    Returns:
        A ComputeProfile instance with the appropriate settings.
    """
    # Manual override takes precedence
    if manual_override == "eco":
        return ECO_PROFILE
    if manual_override == "sweet_spot":
        return SWEET_SPOT_PROFILE
    if manual_override == "overclock":
        return OVERCLOCK_PROFILE

    # Eco mode: battery power or high CPU (> 75%)
    if not is_plugged_in or cpu_percent > 75.0:
        return ECO_PROFILE

    # Overclock mode: plugged in, low CPU (< 40%), and > 4 GB RAM
    if is_plugged_in and cpu_percent < 40.0 and memory_gb > 4.0:
        return OVERCLOCK_PROFILE

    # Sweet spot: default balanced profile
    return SWEET_SPOT_PROFILE


def describe_profile(profile: ComputeProfile) -> str:
    """Return a human-readable description of a compute profile."""
    return (
        f"{profile.name.capitalize()} mode: "
        f"scan every {profile.scan_interval_seconds}s, "
        f"max {profile.max_symbols} symbols, "
        f"{profile.n_trees} trees, "
        f"{profile.monte_carlo_paths} MC paths, "
        f"threshold {profile.confidence_threshold}"
    )

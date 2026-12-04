"""Host vitals for the Diagnostics panel — read-only and dependency-light.

``psutil`` is an optional extra (``pip install "kite-alerts[vitals]"``). When it
is missing, or when the host refuses a probe, this module returns an
``available=False`` reading with a plain-language reason instead of raising. The
dashboard is a monitoring surface: a failed probe must never take it down.

Nothing here is collected in a hosted (read-only) deployment — the CPU and RAM
of a serverless sandbox say nothing about the owner's machine.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..core.clock import Clock, SystemClock, to_ist
from ..prediction.autoclock import compute_compute_profile, describe_profile

#: Shown when psutil is absent. ``kite-alerts[vitals]`` is the documented extra.
PSUTIL_HINT = (
    'psutil is not installed. Install it with `pip install "kite-alerts[vitals]"` '
    "to see CPU, memory, disk and battery here."
)

#: Shown in a hosted deployment, where host metrics are meaningless.
HOSTED_DETAIL = "Host vitals are not collected in hosted mode."


@dataclass(frozen=True, slots=True)
class HostVitals:
    """One reading of the machine running the dashboard."""

    available: bool
    detail: str = ""
    cpu_pct: float | None = None
    ram_used_gb: float | None = None
    ram_total_gb: float | None = None
    ram_free_gb: float | None = None
    disk_free_gb: float | None = None
    battery_pct: int | None = None
    plugged_in: bool | None = None
    uptime_s: float | None = None
    threads: int | None = None
    rss_mb: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


#: A probe returns one reading and never raises.
Probe = Callable[[], HostVitals]


def unavailable(detail: str) -> HostVitals:
    """A reading with every metric blank and one plain-language reason."""
    return HostVitals(available=False, detail=detail)


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


def _gib(value: float) -> float:
    return float(value) / (1024.0**3)


def psutil_probe() -> HostVitals:
    """Read host vitals through psutil (imported lazily; never a hard import)."""
    try:
        import psutil
    except ImportError:
        return unavailable(PSUTIL_HINT)
    try:
        process = psutil.Process(os.getpid())
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(str(Path.home()))
        battery = psutil.sensors_battery()
        uptime = max(0.0, time.time() - float(psutil.boot_time()))
        return HostVitals(
            available=True,
            # interval=None compares against the previous call, which the 2 s
            # dashboard poll makes meaningful; the first call reads 0.0.
            cpu_pct=_round(psutil.cpu_percent(interval=None)),
            ram_used_gb=_round(_gib(memory.total - memory.available), 2),
            ram_total_gb=_round(_gib(memory.total), 2),
            ram_free_gb=_round(_gib(memory.available), 2),
            disk_free_gb=_round(_gib(disk.free), 1),
            battery_pct=None if battery is None else int(battery.percent),
            plugged_in=None if battery is None else bool(battery.power_plugged),
            uptime_s=_round(uptime, 0),
            threads=int(process.num_threads()),
            rss_mb=_round(float(process.memory_info().rss) / (1024.0**2), 1),
        )
    except Exception as exc:  # psutil.Error subclasses; a probe must not crash
        return unavailable(f"Host vitals are unavailable: {type(exc).__name__}.")


def store_sizes(db_path: Path | str | None) -> dict[str, int | None]:
    """Byte sizes of the alert store and its write-ahead log.

    A missing file reads as ``0`` (the store simply has not been created yet);
    ``None`` means the size could not be read at all.
    """
    sizes: dict[str, int | None] = {"db_bytes": None, "wal_bytes": None}
    if db_path is None:
        return sizes
    base = Path(db_path)
    for key, suffix in (("db_bytes", ""), ("wal_bytes", "-wal")):
        candidate = Path(str(base) + suffix)
        try:
            sizes[key] = candidate.stat().st_size if candidate.exists() else 0
        except OSError:
            sizes[key] = None
    return sizes


def vitals_payload(
    *,
    probe: Probe = psutil_probe,
    db_path: Path | str | None = None,
    hosted: bool = False,
    clock: Clock | None = None,
) -> dict[str, Any]:
    """The JSON body of ``GET /api/diagnostics/vitals``.

    Keys are additive and stable: a client that only understands ``cpu_pct``
    keeps working when a later phase adds a column.
    """
    reading = unavailable(HOSTED_DETAIL) if hosted else _safe_probe(probe)
    payload: dict[str, Any] = {
        "ok": True,
        "ts": to_ist((clock or SystemClock()).now()).isoformat(),
        **reading.as_dict(),
        **store_sizes(db_path),
        "compute_profile": compute_profile_payload(reading),
    }
    return payload


#: Gauge stop per profile name, left (0.0) to right (1.0).
PROFILE_FRACTIONS: dict[str, float] = {"eco": 0.0, "sweet_spot": 0.5, "overclock": 1.0}

#: Shown beside the badge: the controller exists but nothing consumes it.
PROFILE_NOTE = "The bot does not apply this profile yet."


def _as_float(value: float | int | None) -> float | None:
    return None if value is None else float(value)


def _profile_reason(*, cpu: float, free_gb: float, plugged: bool, assumed: bool) -> str:
    """Plain-language cause for the chosen profile (one sentence, no jargon)."""
    if not plugged:
        return "On battery power, so the lightest profile is used."
    if cpu > 75.0:
        return f"CPU at {cpu:.0f}%, above the 75% ceiling."
    if cpu < 40.0 and free_gb > 4.0:
        reason = f"Plugged in, CPU {cpu:.0f}% and {free_gb:.1f} GB free RAM."
        if assumed:
            reason += " No battery sensor, so AC power is assumed."
        return reason
    if cpu >= 40.0:
        return f"Plugged in, CPU {cpu:.0f}% (overclock needs under 40%)."
    return f"Plugged in, {free_gb:.1f} GB free RAM (overclock needs over 4 GB)."


def compute_profile_payload(reading: HostVitals) -> dict[str, Any] | None:
    """Derive the Auto-Overclock profile from one reading (``None`` if unknown).

    ``prediction/autoclock.py`` is the single source of truth for the thresholds
    and knob values; this function only feeds it the host numbers and explains
    the outcome. The profile is **not** applied by the bot — ``consumed_by_bot``
    says so, so the panel can label it as a preview rather than a state.
    """
    if not reading.available:
        return None
    cpu = _as_float(reading.cpu_pct)
    free_gb = _as_float(reading.ram_free_gb)
    if cpu is None or free_gb is None:
        return None
    # A machine with no battery sensor (a desktop) cannot be on battery power.
    plugged = True if reading.plugged_in is None else bool(reading.plugged_in)
    profile = compute_compute_profile(
        cpu_percent=cpu,
        battery_percent=float(reading.battery_pct or 0),
        is_plugged_in=plugged,
        memory_gb=free_gb,
    )
    return {
        "name": profile.name,
        "label": profile.name.replace("_", " ").title(),
        "description": describe_profile(profile),
        "reason": _profile_reason(
            cpu=cpu,
            free_gb=free_gb,
            plugged=plugged,
            assumed=reading.plugged_in is None,
        ),
        "fraction": PROFILE_FRACTIONS.get(profile.name, 0.0),
        "knobs": {
            "scan_interval_seconds": profile.scan_interval_seconds,
            "max_symbols": profile.max_symbols,
            "n_trees": profile.n_trees,
            "monte_carlo_paths": profile.monte_carlo_paths,
            "confidence_threshold": profile.confidence_threshold,
        },
        "inputs": {
            "cpu_pct": cpu,
            "ram_free_gb": free_gb,
            "battery_pct": reading.battery_pct,
            "plugged_in": reading.plugged_in,
            "plugged_in_assumed": reading.plugged_in is None,
        },
        "consumed_by_bot": False,
        "note": PROFILE_NOTE,
    }


def _safe_probe(probe: Probe) -> HostVitals:
    """Run *probe*, converting an unexpected raise into an unavailable reading."""
    try:
        return probe()
    except Exception as exc:
        return unavailable(f"Host vitals are unavailable: {type(exc).__name__}.")


__all__ = [
    "HOSTED_DETAIL",
    "PROFILE_FRACTIONS",
    "PROFILE_NOTE",
    "PSUTIL_HINT",
    "HostVitals",
    "Probe",
    "compute_profile_payload",
    "psutil_probe",
    "store_sizes",
    "unavailable",
    "vitals_payload",
]

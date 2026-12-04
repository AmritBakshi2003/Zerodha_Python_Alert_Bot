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
    }
    return payload


def _safe_probe(probe: Probe) -> HostVitals:
    """Run *probe*, converting an unexpected raise into an unavailable reading."""
    try:
        return probe()
    except Exception as exc:
        return unavailable(f"Host vitals are unavailable: {type(exc).__name__}.")


__all__ = [
    "HOSTED_DETAIL",
    "PSUTIL_HINT",
    "HostVitals",
    "Probe",
    "psutil_probe",
    "store_sizes",
    "unavailable",
    "vitals_payload",
]

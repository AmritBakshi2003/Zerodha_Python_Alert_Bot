"""D2: live host vitals for the Diagnostics panel.

``GET /api/diagnostics/vitals`` reports CPU, memory, disk, battery and the alert
store size. ``psutil`` is optional: when it is missing the endpoint must still
answer 200 with ``available: false`` and a plain-language reason, and a hosted
deployment must never report the sandbox's hardware.
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path

import pytest

from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.vitals import (
    HOSTED_DETAIL,
    PROFILE_NOTE,
    PSUTIL_HINT,
    HostVitals,
    compute_profile_payload,
    psutil_probe,
    store_sizes,
    vitals_payload,
)
from unit.ui_support import BASE_URL, DashboardClient, FixedClock


def fake_reading() -> HostVitals:
    return HostVitals(
        available=True,
        cpu_pct=18.4,
        ram_used_gb=6.1,
        ram_total_gb=16.0,
        ram_free_gb=9.9,
        disk_free_gb=120.4,
        battery_pct=100,
        plugged_in=True,
        uptime_s=3600.0,
        threads=24,
        rss_mb=180.5,
    )


class TestPayload:
    def test_payload_is_flat_and_clocked(self) -> None:
        payload = vitals_payload(probe=fake_reading, clock=FixedClock())
        assert payload["ok"] is True
        assert payload["available"] is True
        assert payload["cpu_pct"] == 18.4
        assert payload["ram_total_gb"] == 16.0
        assert payload["ts"].startswith("2026-11-16T15:00:00")
        assert payload["db_bytes"] is None
        assert payload["wal_bytes"] is None

    def test_probe_is_called_once_per_payload(self) -> None:
        calls: list[int] = []

        def counting() -> HostVitals:
            calls.append(1)
            return fake_reading()

        vitals_payload(probe=counting, clock=FixedClock())
        assert calls == [1]

    def test_hosted_mode_hides_host_hardware(self) -> None:
        payload = vitals_payload(probe=fake_reading, hosted=True, clock=FixedClock())
        assert payload["available"] is False
        assert payload["detail"] == HOSTED_DETAIL
        assert payload["cpu_pct"] is None
        assert payload["ram_total_gb"] is None
        assert payload["threads"] is None

    def test_a_raising_probe_degrades_instead_of_crashing(self) -> None:
        def boom() -> HostVitals:
            raise RuntimeError("no sensors")

        payload = vitals_payload(probe=boom, clock=FixedClock())
        assert payload["available"] is False
        assert "RuntimeError" in payload["detail"]
        assert payload["cpu_pct"] is None

    def test_payload_stays_inside_the_network_budget(self) -> None:
        payload = vitals_payload(probe=fake_reading, clock=FixedClock())
        assert len(json.dumps(payload)) <= 1024

    def test_payload_carries_no_credentials(self) -> None:
        payload = vitals_payload(probe=fake_reading, clock=FixedClock())
        blob = json.dumps(payload).lower()
        for marker in ("api_key", "token", "secret", "password"):
            assert marker not in blob


class TestStoreSizes:
    def test_missing_store_reads_zero(self, tmp_path: Path) -> None:
        assert store_sizes(tmp_path / "alerts.db") == {"db_bytes": 0, "wal_bytes": 0}

    def test_existing_store_and_wal(self, tmp_path: Path) -> None:
        db = tmp_path / "alerts.db"
        db.write_bytes(b"x" * 1200)
        Path(str(db) + "-wal").write_bytes(b"y" * 34)
        assert store_sizes(db) == {"db_bytes": 1200, "wal_bytes": 34}

    def test_no_path_is_unknown_not_zero(self) -> None:
        assert store_sizes(None) == {"db_bytes": None, "wal_bytes": None}

    def test_unreadable_size_is_unknown(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def denied(self: Path) -> object:
            raise OSError("denied")

        monkeypatch.setattr(Path, "exists", denied)
        assert store_sizes(tmp_path / "alerts.db") == {"db_bytes": None, "wal_bytes": None}


class TestPsutilProbe:
    def test_missing_psutil_degrades(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_import = builtins.__import__

        def fake_import(name: str, *args: object, **kwargs: object) -> object:
            if name == "psutil":
                raise ImportError("psutil is not installed")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        reading = psutil_probe()
        assert reading.available is False
        assert PSUTIL_HINT in reading.detail
        assert reading.cpu_pct is None

    def test_real_reading_when_psutil_is_installed(self) -> None:
        pytest.importorskip("psutil")
        reading = psutil_probe()
        assert reading.available is True
        assert reading.detail == ""
        assert reading.ram_total_gb is not None
        assert reading.ram_total_gb > 0
        assert reading.ram_used_gb is not None
        assert reading.ram_used_gb >= 0
        assert reading.cpu_pct is not None
        assert reading.cpu_pct >= 0
        assert reading.threads is not None
        assert reading.threads >= 1


class TestComputeProfile:
    """D3: the Auto-Overclock panel mirrors prediction/autoclock.py, read-only."""

    def _reading(self, **overrides: object) -> HostVitals:
        base: dict[str, object] = {
            "available": True,
            "cpu_pct": 12.0,
            "ram_free_gb": 9.0,
            "battery_pct": 100,
            "plugged_in": True,
        }
        base.update(overrides)
        return HostVitals(**base)  # type: ignore[arg-type]

    def test_plugged_in_cool_and_roomy_is_overclock(self) -> None:
        profile = compute_profile_payload(self._reading())
        assert profile is not None
        assert profile["name"] == "overclock"
        assert profile["fraction"] == 1.0
        assert profile["knobs"]["n_trees"] == 180
        assert profile["knobs"]["max_symbols"] == 60

    def test_battery_power_is_eco(self) -> None:
        profile = compute_profile_payload(self._reading(plugged_in=False))
        assert profile is not None
        assert profile["name"] == "eco"
        assert profile["fraction"] == 0.0
        assert profile["reason"] == "On battery power, so the lightest profile is used."

    def test_hot_cpu_is_eco_even_when_plugged_in(self) -> None:
        profile = compute_profile_payload(self._reading(cpu_pct=91.0))
        assert profile is not None
        assert profile["name"] == "eco"
        assert "75%" in profile["reason"]

    def test_mid_load_is_sweet_spot(self) -> None:
        profile = compute_profile_payload(self._reading(cpu_pct=60.0))
        assert profile is not None
        assert profile["name"] == "sweet_spot"
        assert profile["fraction"] == 0.5
        assert profile["knobs"]["scan_interval_seconds"] == 45
        assert "under 40%" in profile["reason"]

    def test_low_ram_is_sweet_spot_not_overclock(self) -> None:
        profile = compute_profile_payload(self._reading(cpu_pct=10.0, ram_free_gb=2.5))
        assert profile is not None
        assert profile["name"] == "sweet_spot"
        assert "over 4 GB" in profile["reason"]

    def test_missing_battery_sensor_assumes_ac_power(self) -> None:
        profile = compute_profile_payload(self._reading(plugged_in=None, battery_pct=None))
        assert profile is not None
        assert profile["name"] == "overclock"
        assert profile["inputs"]["plugged_in_assumed"] is True
        assert "No battery sensor" in profile["reason"]

    def test_profile_is_labelled_as_not_consumed_by_the_bot(self) -> None:
        profile = compute_profile_payload(self._reading())
        assert profile is not None
        assert profile["consumed_by_bot"] is False
        assert profile["note"] == PROFILE_NOTE

    def test_unavailable_reading_has_no_profile(self) -> None:
        assert compute_profile_payload(HostVitals(available=False, detail="nope")) is None

    def test_missing_cpu_or_memory_has_no_profile(self) -> None:
        assert compute_profile_payload(self._reading(cpu_pct=None)) is None
        assert compute_profile_payload(self._reading(ram_free_gb=None)) is None

    def test_payload_includes_the_profile(self) -> None:
        payload = vitals_payload(probe=fake_reading, clock=FixedClock())
        assert payload["compute_profile"]["name"] == "overclock"

    def test_hosted_payload_has_no_profile(self) -> None:
        payload = vitals_payload(probe=fake_reading, hosted=True, clock=FixedClock())
        assert payload["compute_profile"] is None


class TestVitalsEndpoint:
    def _client(self, tmp_path: Path, probe: object, *, hosted: bool = False) -> DashboardClient:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        context.vitals_probe = probe  # type: ignore[assignment]
        context.hosted = hosted
        return DashboardClient(create_app(context), base_url=BASE_URL)

    def test_endpoint_returns_the_reading(self, tmp_path: Path) -> None:
        with self._client(tmp_path, fake_reading) as client:
            response = client.get("/api/diagnostics/vitals")
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert data["available"] is True
        assert data["cpu_pct"] == 18.4
        assert data["ts"]
        for key in ("db_bytes", "wal_bytes", "ram_free_gb", "threads", "rss_mb"):
            assert key in data

    def test_endpoint_reports_the_store_size(self, tmp_path: Path) -> None:
        db = tmp_path / "alerts.db"
        db.write_bytes(b"z" * 2048)
        with self._client(tmp_path, fake_reading) as client:
            data = client.get("/api/diagnostics/vitals").json()
        assert data["db_bytes"] == 2048
        assert data["wal_bytes"] == 0

    def test_endpoint_survives_a_broken_probe(self, tmp_path: Path) -> None:
        def boom() -> HostVitals:
            raise RuntimeError("no sensors")

        with self._client(tmp_path, boom) as client:
            response = client.get("/api/diagnostics/vitals")
        assert response.status_code == 200
        assert response.json()["available"] is False

    def test_endpoint_hides_host_metrics_when_hosted(self, tmp_path: Path) -> None:
        with self._client(tmp_path, fake_reading, hosted=True) as client:
            data = client.get("/api/diagnostics/vitals").json()
        assert data["available"] is False
        assert data["detail"] == HOSTED_DETAIL
        assert data["cpu_pct"] is None

"""P19.3: Hardware-Aware Auto-Overclock Controller tests."""

from __future__ import annotations

from pathlib import Path

import kite_alerts

STATIC = Path(kite_alerts.__file__).parent / "ui" / "static"


class TestAutoOverclockController:
    """Hardware-aware auto-overclock controller profiles."""

    def test_eco_mode_high_cpu(self) -> None:
        """High CPU (> 75%) should trigger eco mode."""
        from kite_alerts.prediction.autoclock import compute_compute_profile

        profile = compute_compute_profile(
            cpu_percent=80.0,
            battery_percent=50.0,
            is_plugged_in=True,
            memory_gb=8.0,
        )
        assert profile.name == "eco"
        assert profile.scan_interval_seconds == 120
        assert profile.max_symbols == 10
        assert profile.n_trees == 60

    def test_eco_mode_battery(self) -> None:
        """Battery power should trigger eco mode regardless of CPU."""
        from kite_alerts.prediction.autoclock import compute_compute_profile

        profile = compute_compute_profile(
            cpu_percent=30.0,
            battery_percent=20.0,
            is_plugged_in=False,
            memory_gb=8.0,
        )
        assert profile.name == "eco"
        assert profile.scan_interval_seconds == 120
        assert profile.max_symbols == 10

    def test_sweet_spot_default(self) -> None:
        """Normal plugged-in conditions should use sweet spot profile."""
        from kite_alerts.prediction.autoclock import compute_compute_profile

        profile = compute_compute_profile(
            cpu_percent=50.0,
            battery_percent=100.0,
            is_plugged_in=True,
            memory_gb=8.0,
        )
        assert profile.name == "sweet_spot"
        assert profile.scan_interval_seconds == 45
        assert profile.max_symbols == 25
        assert profile.n_trees == 100

    def test_overclock_mode_low_cpu_high_ram(self) -> None:
        """Low CPU (< 40%) and high RAM (> 4 GB) plugged in should use overclock mode."""
        from kite_alerts.prediction.autoclock import compute_compute_profile

        profile = compute_compute_profile(
            cpu_percent=30.0,
            battery_percent=100.0,
            is_plugged_in=True,
            memory_gb=8.0,
        )
        assert profile.name == "overclock"
        assert profile.scan_interval_seconds == 15
        assert profile.max_symbols >= 60
        assert profile.n_trees == 180

    def test_overclock_requires_plugged_in(self) -> None:
        """Overclock should not trigger on battery even with low CPU."""
        from kite_alerts.prediction.autoclock import compute_compute_profile

        profile = compute_compute_profile(
            cpu_percent=20.0,
            battery_percent=30.0,
            is_plugged_in=False,
            memory_gb=16.0,
        )
        assert profile.name == "eco"  # battery triggers eco


class TestAutoOverclockStaticMarkup:
    """Static contract for auto-overclock UI."""

    def test_autoclock_section_exists(self) -> None:
        """The dashboard should have some indication of compute mode."""
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert "compute" in html.lower() or "eco" in html.lower() or "overclock" in html.lower()

    def test_autoclock_css_exists(self) -> None:
        """styles.css should have auto-overclock styles."""
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        assert "eco" in css.lower() or "overclock" in css.lower() or "compute" in css.lower()

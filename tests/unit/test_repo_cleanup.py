"""P10: proven-dead code and stale claims must not creep back in."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEAD_SYMBOLS = (
    ("src/kite_alerts/backtest/replay.py", "default_horizons_label"),
    ("src/kite_alerts/cli/login_cmd.py", "login_main"),
    ("src/kite_alerts/cli/run.py", "EXIT_DATA"),
    ("src/kite_alerts/core/calendar.py", "SESSION_STATES"),
    ("src/kite_alerts/core/calendar.py", "PRE_OPEN_PHASES"),
    ("src/kite_alerts/core/clock.py", "NAIVE_ASSUMED_ZONE"),
    ("src/kite_alerts/core/clock.py", "ceil_minute"),
    ("src/kite_alerts/core/errors.py", "OrderApiForbiddenError"),
    ("src/kite_alerts/core/models.py", "coerce_sequence"),
    ("src/kite_alerts/ui/chart/types.py", "FetchOutcome"),
    ("src/kite_alerts/ui/kite_connect.py", "CANCELLED"),
    ("src/kite_alerts/ui/live_feed.py", "_HEARTBEAT_INTERVAL"),
    ("src/kite_alerts/ui/live_feed.py", "_CLOCK_SKEW_WARN"),
    ("src/kite_alerts/ui/settings_schema.py", "CONNECT_GROUP"),
    ("tests/conftest.py", "PREVIOUS_DAY"),
)


def test_proven_dead_symbols_are_removed() -> None:
    removed: list[str] = []
    for relpath, name in DEAD_SYMBOLS:
        text = (ROOT / relpath).read_text(encoding="utf-8")
        pattern = rf"^(?:def|class|{name}\s*=|@pytest.fixture).*?\b{re.escape(name)}\b"
        if re.search(pattern, text, flags=re.MULTILINE):
            removed.append(f"{relpath}:{name}")
    assert not removed, "still defined: " + ", ".join(removed)


def test_unused_conftest_fixtures_are_removed() -> None:
    text = (ROOT / "tests/conftest.py").read_text(encoding="utf-8")
    for name in ("memory_store", "demo_frames", "trending_up_frame", "make_holidays", "monday"):
        assert f"def {name}(" not in text, name


def test_stale_route_documentation_is_corrected() -> None:
    roadmap = (ROOT / "docs/ROADMAP.md").read_text(encoding="utf-8")
    assert "`Read-only SQLite alert history explorer (`/api/alerts`)" not in roadmap
    assert "from `/api/alerts`" not in roadmap
    assert "`/api/alerts/history`" in roadmap


def test_kite_live_is_no_longer_described_as_unimplemented() -> None:
    data_sources = (ROOT / "docs/data-sources.md").read_text(encoding="utf-8")
    assert "Kite live (C4, not implemented)" not in data_sources
    assert "C4 will add the streaming feed" not in data_sources

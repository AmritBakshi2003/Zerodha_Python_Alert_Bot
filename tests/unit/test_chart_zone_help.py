"""The chart-zone help registry must match the page in both directions."""

from __future__ import annotations

import json
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "kite_alerts" / "ui" / "static"
INDEX = STATIC / "index.html"
REGISTRY = STATIC / "help" / "chart-zone.json"
REQUIRED_FIELDS = {"title", "what", "data_source", "status", "where_used"}


def _page_ids() -> set[str]:
    text = INDEX.read_text(encoding="utf-8")
    return set(re.findall(r'data-help-id="([a-z0-9-]+)"', text))


def _registry() -> dict[str, dict[str, str]]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def test_every_help_id_has_an_entry() -> None:
    entries = _registry()
    missing = sorted(help_id for help_id in _page_ids() if help_id not in entries)
    assert not missing, f"data-help-id without a registry entry: {missing}"


def test_every_entry_is_used_on_the_page() -> None:
    page = _page_ids()
    unused = sorted(help_id for help_id in _registry() if help_id not in page)
    assert not unused, f"registry entry never used by the page: {unused}"


def test_entries_have_the_required_fields_and_no_claims() -> None:
    for help_id, entry in _registry().items():
        assert set(entry) >= REQUIRED_FIELDS, help_id
        assert all(str(entry[field]).strip() for field in REQUIRED_FIELDS), help_id
        blob = " ".join(str(value) for value in entry.values())
        assert "VERIFIED" not in blob, help_id
        assert "guaranteed" not in blob.lower(), help_id


def test_chart_zone_script_loads_the_registry() -> None:
    script = (STATIC / "chart_zone.js").read_text(encoding="utf-8")
    assert "chart-zone.json" in script
    assert "data-help-id" in script


def test_new_zone_sits_between_the_chart_and_the_lower_row() -> None:
    text = INDEX.read_text(encoding="utf-8")
    chart = text.index('id="chart-panel"')
    zone = text.index('id="chart-zone"')
    lower = text.index('class="chart-lower"')
    assert chart < zone < lower
    projection = text.index('id="projection-panel"')
    sectors = text.index('id="sector-board"')
    grid = text.index('id="grid-eod"')
    insights = text.index('id="chart-insights"')
    assert zone < projection < sectors < grid < insights < lower


def test_new_zone_stacks_below_1100_pixels() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert "@media (max-width: 1100px)" in css
    assert ".chart-zone-top { grid-template-columns: 1fr; }" in css


def test_app_loads_the_zone_alongside_the_chart() -> None:
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'from "./chart_zone.js"' in app
    assert "onShowChartZone()" in app

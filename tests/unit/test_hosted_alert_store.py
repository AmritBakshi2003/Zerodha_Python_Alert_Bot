from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL


class TestHostedAlertStoreFallback:
    def test_unwritable_project_path_falls_back_to_writable_tmp(self, tmp_path: Path) -> None:
        blocked = tmp_path / "blocked"
        blocked.write_text("a file, not a directory", encoding="utf-8")
        context = build_context(env_file=blocked / ".env", db_path=tmp_path / "alerts.db")
        store = context.ui_alert_store
        assert store is not None, "no alert store means hosted alerts cannot be shown"
        assert str(store.path).startswith(tempfile.gettempdir())

    def test_ui_alerts_endpoint_reports_the_fallback_store_as_available(
        self, tmp_path: Path
    ) -> None:
        blocked = tmp_path / "blocked"
        blocked.write_text("a file, not a directory", encoding="utf-8")
        context = build_context(env_file=blocked / ".env", db_path=tmp_path / "alerts.db")
        client = TestClient(create_app(context), base_url=BASE_URL)
        payload = client.get("/api/ui-alerts").json()
        assert payload["available"] is True
        assert payload["items"] == []
        assert {source["badge"] for source in payload["sources"]} == {
            "DELAYED",
            "SHOWCASE",
            "DELAYED-MODEL",
            "SHOWCASE-MODEL",
        }

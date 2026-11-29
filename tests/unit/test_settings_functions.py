"""P12 follow-up: Settings functions must behave consistently for real users."""

from __future__ import annotations

from pathlib import Path

import pytest

from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient


class TestSettingsFunctions:
    def test_check_uses_the_same_clean_environment_as_save(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = tmp_path / ".env"
        env.write_text("SYMBOLS=NSE:TEST\nEMA_FAST=not-a-number\n", encoding="utf-8")
        monkeypatch.setenv("EMA_FAST", "12")  # shell override must not mask a bad file
        context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            response = client.post("/api/settings/check")
        assert response.status_code == 422, response.text
        assert "EMA_FAST" in response.json()["message"]

    def test_secret_save_message_is_not_duplicated(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("SYMBOLS=NSE:TEST\n", encoding="utf-8")
        context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
        context.settings_store.min_interval = 0
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            body = client.put(
                "/api/settings",
                json={"values": {"TELEGRAM_BOT_TOKEN": "123456:FAKE-TELEGRAM-TOKEN-VALUE"}},
            ).json()
        assert body["ok"] is True
        assert "Saved securely. Saved." not in body["message"]

    def test_rate_limit_message_names_the_wait(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("SYMBOLS=NSE:TEST\n", encoding="utf-8")
        context = build_context(env_file=env, db_path=tmp_path / "alerts.db")
        context.settings_store.min_interval = 1.0
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            client.put("/api/settings", json={"values": {"EMA_FAST": 10}})
            body = client.put("/api/settings", json={"values": {"EMA_FAST": 11}}).json()
        assert body["ok"] is False
        assert "second" in body["message"].lower()


class TestSettingsStaticFunctions:
    def test_check_validation_uses_clean_environment(self) -> None:
        text = Path("src/kite_alerts/ui/settings_store.py").read_text(encoding="utf-8")
        assert "load_settings(self.env_file, environ={})" in text

    def test_hosted_read_only_disables_the_whole_page(self) -> None:
        text = Path("src/kite_alerts/ui/static/settings.js").read_text(encoding="utf-8")
        assert 'applyReadOnly(byId("page-settings"))' in text

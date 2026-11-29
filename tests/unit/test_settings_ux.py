"""P12 settings UX: failing-first tests for tiered, simpler settings."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.settings_schema import ENV_KEYS, SETTINGS_SPECS, tier_of
from unit.ui_support import BASE_URL

STATIC = Path("src/kite_alerts/ui/static")


class TestSettingsTiers:
    def test_every_spec_has_a_valid_tier(self) -> None:
        for spec in SETTINGS_SPECS:
            assert tier_of(spec) in {"basic", "tune", "expert", "hidden"}, spec.env

    def test_basic_tier_is_exactly_the_onboarding_set(self) -> None:
        basic = {spec.env for spec in SETTINGS_SPECS if tier_of(spec) == "basic"}
        assert basic == {
            "SYMBOLS",
            "NOTIFY_CHANNELS",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
            "SLACK_WEBHOOK_URL",
            "WARMUP_DAYS",
        }

    def test_hidden_keys_remain_writable(self) -> None:
        hidden = {spec.env for spec in SETTINGS_SPECS if tier_of(spec) == "hidden"}
        assert "HTTP_PORT" in hidden
        assert "HTTP_ALLOW_PUBLIC" in hidden
        for key in hidden:
            assert key in ENV_KEYS


class TestSettingsPayload:
    def test_payload_carries_tiers_and_read_only_flag(self, tmp_path: Path) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        client = TestClient(create_app(context), base_url=BASE_URL)
        payload = client.get("/api/settings").json()
        assert "read_only" in payload
        assert payload["read_only"] is False
        fields = [field for group in payload["groups"] for field in group["fields"]]
        assert fields
        assert all("tier" in field for field in fields)
        assert {field["key"] for field in fields if field["tier"] == "basic"} == {
            "SYMBOLS",
            "NOTIFY_CHANNELS",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
            "SLACK_WEBHOOK_URL",
            "WARMUP_DAYS",
        }

    def test_hosted_payload_is_read_only(self, tmp_path: Path) -> None:
        context = build_context(
            env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db", hosted=True
        )
        client = TestClient(create_app(context), base_url=BASE_URL)
        payload = client.get("/api/settings").json()
        assert payload["read_only"] is True


class TestSettingsStaticUX:
    def test_conditional_reveal_and_defaults(self) -> None:
        js = (STATIC / "settings.js").read_text(encoding="utf-8")
        assert "Reset to default" in js
        assert "field.default" in js
        assert "toggleChannelFields" in js

    def test_broken_config_recovery_panel(self) -> None:
        js = (STATIC / "settings.js").read_text(encoding="utf-8")
        assert "reset-all-confirm" in js
        assert "settings_error" in js or "settings-error" in js

    def test_accessibility_links(self) -> None:
        js = (STATIC / "settings.js").read_text(encoding="utf-8")
        assert "aria-describedby" in js
        assert 'createElement("fieldset")' in js.replace("'", '"')

    def test_hosted_banner_is_text_not_hidden_page(self) -> None:
        js = (STATIC / "settings.js").read_text(encoding="utf-8")
        assert "read_only" in js
        assert "read-only on this hosted page" in js.lower()

"""P11 correctness fixes: failing-first tests on base."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests

from kite_alerts.config.settings import Settings, load_settings
from kite_alerts.core.errors import ConfigError
from kite_alerts.core.models import Message
from kite_alerts.notifiers.base import RateLimitedError
from kite_alerts.notifiers.telegram import TelegramNotifier
from kite_alerts.ui.multi_source_alerts import enabled_sources, notify_sources


class TestChartAlertSettings:
    def test_env_keys_are_read_from_dotenv_without_warnings(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text(
            "KITE_ALERTS_ALERT_SOURCES=nse_delayed,crypto_showcase\n"
            "KITE_ALERTS_NOTIFY_SOURCES=nse_delayed\n",
            encoding="utf-8",
        )
        settings = load_settings(env)
        assert settings.alert_sources == "nse_delayed,crypto_showcase"
        assert settings.notify_sources == "nse_delayed"
        assert settings.env_warnings == ()

    def test_source_helpers_accept_loaded_settings(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("KITE_ALERTS_ALERT_SOURCES", raising=False)
        monkeypatch.delenv("KITE_ALERTS_NOTIFY_SOURCES", raising=False)
        settings = Settings(
            alert_sources="nse_delayed, crypto_showcase", notify_sources="nse_delayed"
        )
        assert enabled_sources(settings=settings) == ("nse_delayed", "crypto_showcase")
        assert notify_sources(settings=settings) == ("nse_delayed",)


class TestTelegram429:
    def test_body_level_429_honours_retry_after(self, monkeypatch: pytest.MonkeyPatch) -> None:
        response = requests.Response()
        response.status_code = 200
        response._content = (
            b'{"ok":false,"error_code":429,"description":"Too Many Requests",'
            b'"parameters":{"retry_after":7}}'
        )

        class Session(requests.Session):
            def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
                return response

        notifier = TelegramNotifier(
            bot_token="123456:FAKE-TELEGRAM-TOKEN-VALUE",
            chat_id="4242",
            session=Session(),
        )
        with pytest.raises(RateLimitedError) as exc:
            notifier.send(Message(text="hello"))
        assert exc.value.retry_after == 7

    def test_chat_id_must_be_numeric(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text(
            "NOTIFY_CHANNELS=console,telegram\n"
            "TELEGRAM_BOT_TOKEN=123456:FAKE-TELEGRAM-TOKEN-VALUE\n"
            "TELEGRAM_CHAT_ID=not-a-number\n",
            encoding="utf-8",
        )
        with pytest.raises(ConfigError):
            load_settings(env)


class TestStaticTruth:
    def test_connect_state_cookie_is_secure(self) -> None:
        text = Path("src/kite_alerts/ui/routes/kite.py").read_text(encoding="utf-8")
        assert "secure=request_is_https(request)" in text

    def test_app_docstring_has_no_removed_routes(self) -> None:
        text = Path("src/kite_alerts/ui/app.py").read_text(encoding="utf-8")
        assert "/api/replay" not in text
        assert "/api/run" not in text

    def test_asgi_docstring_matches_opt_in_hosted_mode(self) -> None:
        text = Path("asgi.py").read_text(encoding="utf-8")
        assert "read-only demo shell" not in text

    def test_notification_health_is_surfaced_in_status(self) -> None:
        from kite_alerts.config.settings import Settings
        from kite_alerts.ui.status import StatusService

        settings = Settings()
        service = StatusService(
            settings,
            probe=lambda _url, _timeout: (
                200,
                {
                    "status": "ok",
                    "notifications": {"failed": 2, "dead_letters": 1, "queue_depth": 0},
                },
            ),
        )
        snapshot = service.snapshot()
        assert snapshot.notifications is not None
        assert snapshot.notifications["dead_letters"] == 1

    def test_dashboard_renders_notification_warning(self) -> None:
        app = Path("src/kite_alerts/ui/static/app.js").read_text(encoding="utf-8")
        html = Path("src/kite_alerts/ui/static/index.html").read_text(encoding="utf-8")
        assert 'id="notification-warning"' in html
        assert "data.status.notifications" in app

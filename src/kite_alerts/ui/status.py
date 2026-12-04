"""Is the bot running? Ask its existing ``/health`` endpoint.

The dashboard never starts or stops the bot in C1; it only reports whether the
bot's own health server answers. No credentials are involved: ``/health`` is a
plain loopback endpoint that the headless runner already exposes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import requests

from ..config.settings import Settings
from ..core.clock import Clock, SystemClock, to_ist

log = logging.getLogger(__name__)

#: ``(status_code, payload)`` or ``None`` when nothing answered.
Probe = Callable[[str, float], "tuple[int, dict[str, Any]] | None"]

PROBE_TIMEOUT_SECONDS = 0.7

NOT_RUNNING_DETAIL = (
    "Start the bot in another window with `kite-alerts run`. "
    "This dashboard only watches it — it never starts trading or sends orders."
)
DISABLED_DETAIL = (
    "The bot's health check is switched off (HTTP_ENABLED=false). "
    "Set HTTP_ENABLED=true in .env and restart the bot to see its status here."
)
NO_SETTINGS_DETAIL = (
    "The dashboard could not read your settings, so it cannot find the bot. "
    "Fix the .env message below and restart the dashboard."
)


def http_probe(
    url: str, timeout: float = PROBE_TIMEOUT_SECONDS
) -> tuple[int, dict[str, Any]] | None:
    """GET ``url`` and return its JSON body; ``None`` when nothing is listening."""
    try:
        response = requests.get(url, timeout=timeout)
    except requests.RequestException:
        return None
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return response.status_code, payload if isinstance(payload, dict) else {}


@dataclass(frozen=True, slots=True)
class BotStatus:
    """A plain-language health snapshot for the dashboard's status card."""

    running: bool
    label: str
    detail: str
    endpoint: str
    health_status: str | None = None
    #: Delivery health from the bot's hub (failed sends / dead letters), if any.
    notifications: dict[str, Any] | None = None
    checked_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


#: Shown when the bot is not answering, so there are no delivery counters yet.
DELIVERY_NEEDS_BOT = (
    "Delivery counters live in the bot's health check. Start `kite-alerts run` "
    "to see sent, failed and dead-letter totals here."
)
#: Shown when the bot answers but its health payload has no hub counters.
DELIVERY_NO_COUNTERS = (
    "The bot's health check answered but did not report delivery counters. "
    "Restart it on a version that exposes `notifications`."
)
#: Not every hub counter is present on every version; keep the payload bounded.
DELIVERY_CHANNEL_LIMIT = 8


def _counter(value: object) -> int | None:
    """A non-negative integer from JSON, or ``None`` when it is not one."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and value >= 0:
        return int(value)
    return None


def notification_health(status: BotStatus) -> dict[str, Any]:
    """Normalise the bot's hub counters for the delivery donut.

    The dashboard never invents a delivery number. When the bot is not running
    (or answers without the ``notifications`` block) every count is ``None`` and
    ``detail`` says why, so the UI can show "unknown" instead of a green zero.
    """
    blank: dict[str, Any] = {
        "available": False,
        "detail": "",
        "channels": [],
        "sent": None,
        "failed": None,
        "dead_letters": None,
        "dropped": None,
        "queue_depth": None,
        "attempted": None,
    }
    if not status.running:
        return {**blank, "detail": DELIVERY_NEEDS_BOT}
    raw = status.notifications
    if not isinstance(raw, dict):
        return {**blank, "detail": DELIVERY_NO_COUNTERS}
    sent = _counter(raw.get("sent"))
    failed = _counter(raw.get("failed"))
    channels = raw.get("channels")
    names = (
        [str(item)[:40] for item in channels if str(item).strip()][:DELIVERY_CHANNEL_LIMIT]
        if isinstance(channels, (list, tuple))
        else []
    )
    return {
        "available": True,
        "detail": "",
        "channels": names,
        "sent": sent,
        "failed": failed,
        "dead_letters": _counter(raw.get("dead_letters")),
        "dropped": _counter(raw.get("dropped")),
        "queue_depth": _counter(raw.get("queue_depth")),
        "attempted": None if sent is None or failed is None else sent + failed,
    }


class StatusService:
    def __init__(
        self,
        settings: Settings | None,
        *,
        probe: Probe = http_probe,
        clock: Clock | None = None,
    ) -> None:
        self._settings = settings
        self._probe = probe
        self._clock = clock or SystemClock()

    def update_settings(self, settings: Settings | None) -> None:
        """Follow a settings save without rebuilding the whole context."""
        self._settings = settings

    def endpoint(self) -> str:
        if self._settings is None:
            return ""
        observability = self._settings.observability
        host = observability.http_host
        if host not in ("127.0.0.1", "localhost"):
            # The health server may be bound to any loopback name; probe it there.
            host = "127.0.0.1"
        host = "127.0.0.1" if host == "localhost" else host
        return f"http://{host}:{observability.http_port}/health"

    def snapshot(self) -> BotStatus:
        now = to_ist(self._clock.now()).strftime("%H:%M:%S")
        if self._settings is None:
            return BotStatus(
                running=False,
                label="Bot not running",
                detail=NO_SETTINGS_DETAIL,
                endpoint="",
                checked_at=now,
            )
        if not self._settings.observability.http_enabled:
            return BotStatus(
                running=False,
                label="Bot not running",
                detail=DISABLED_DETAIL,
                endpoint="",
                checked_at=now,
            )

        url = self.endpoint()
        try:
            result = self._probe(url, PROBE_TIMEOUT_SECONDS)
        except Exception:  # a status probe must never take the dashboard down
            log.debug("health probe raised", exc_info=True)
            result = None

        if result is None:
            return BotStatus(
                running=False,
                label="Bot not running",
                detail=NOT_RUNNING_DETAIL,
                endpoint=url,
                checked_at=now,
            )

        code, payload = result
        health_status = str(payload.get("status") or ("ok" if code == 200 else "unknown"))
        if code == 200 and health_status == "ok":
            detail = "Connected to the bot's health check. Market data looks healthy."
        elif code == 200:
            detail = f"The bot is running and reports '{health_status}'."
        else:
            detail = (
                f"The bot is running but its health check returns '{health_status}'. "
                "Check the window running `kite-alerts run` for the reason."
            )
        notifications = payload.get("notifications")
        return BotStatus(
            running=True,
            label="Bot running",
            detail=detail,
            endpoint=url,
            health_status=health_status,
            notifications=notifications if isinstance(notifications, dict) else None,
            checked_at=now,
        )

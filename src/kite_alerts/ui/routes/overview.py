"""Read-only dashboard routes: about, status and the alert-history feed."""

from __future__ import annotations

import platform
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request, Response

from ..multi_source_alerts import SOURCE_PROFILES, enabled_sources, notify_sources
from ..security import request_is_https, resolve_csrf, set_csrf_cookie
from ..vitals import vitals_payload
from .shared import (
    ALERTS_ONLY_STATEMENT,
    ATTRIBUTION,
    FIRST_DAY_CHECKLIST,
    MODE,
    _resolved_paths,
)

if TYPE_CHECKING:
    from ..app import UiContext


def _upstox_available(settings: Any) -> bool:
    """Whether an Upstox token is configured and unexpired (no network call)."""
    from ..chart.upstox_source import EXPIRY_ENV, TOKEN_ENV, upstox_connection_state

    environ = None
    if settings is not None:
        environ = {
            TOKEN_ENV: settings.upstox_access_token.get_secret_value(),
            EXPIRY_ENV: settings.upstox_token_expiry or "",
        }
    available, _reason = upstox_connection_state(environ)
    return bool(available)


def overview_router(context: UiContext) -> APIRouter:
    """Build the router for /api/about, /api/about.paths and /api/status."""
    router = APIRouter()

    @router.get("/api/about")
    def about(request: Request, response: Response) -> dict[str, Any]:
        holidays = context.chart.holiday_summary() if context.chart is not None else None
        settings = context.settings
        token, issued = resolve_csrf(request)
        if issued:
            set_csrf_cookie(response, token, secure=request_is_https(request))
        payload: dict[str, Any] = {
            "version": context.version,
            "mode": MODE,
            "alerts_only": True,
            "alerts_only_statement": ALERTS_ONLY_STATEMENT,
            "hosted": bool(context.hosted),
            "checklist": list(FIRST_DAY_CHECKLIST),
            "attribution": dict(ATTRIBUTION),
            "settings_error": context.settings_error,
            "kite_configured": bool(settings and settings.kite.api_key),
            "token_present": bool(settings and settings.kite.token),
            "upstox_available": _upstox_available(settings),
            "holidays": holidays,
            "simulate_kite": context.simulate_kite,
            "demo": True,
            "redirect_url": context.kite.redirect_url if context.kite else "",
            "csrf_token": token,
            "paths": _resolved_paths(context),
            "alert_sources": list(enabled_sources(settings=settings)),
            "notify_sources": list(notify_sources(settings=settings)),
            "alert_source_labels": {
                key: {"label": p.label, "badge": p.badge, "market": p.market}
                for key, p in SOURCE_PROFILES.items()
            },
        }
        return payload

    @router.get("/api/about.paths")
    def about_paths() -> dict[str, Any]:
        return _resolved_paths(context)

    @router.get("/api/status")
    def status() -> dict[str, Any]:
        return {
            "status": context.status.snapshot().as_dict(),
            "today": context.history.today_counts(),
            "version": context.version,
            "mode": MODE,
            "alerts_only": True,
            "settings_error": context.settings_error,
            "warnings": context.settings.warnings_list() if context.settings else [],
        }

    @router.get("/api/diagnostics/vitals")
    def diagnostics_vitals() -> dict[str, Any]:
        """Host CPU/RAM/disk plus the alert store size (read-only, no secrets)."""
        return vitals_payload(
            probe=context.vitals_probe,
            db_path=getattr(context.history, "path", None),
            hosted=bool(context.hosted),
        )

    @router.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, Any]:
        """Cheap liveness probe: no secrets, no network, no filesystem writes."""
        return {
            "ok": True,
            "version": context.version,
            "hosted": bool(context.hosted),
            "python": platform.python_version(),
        }

    return router

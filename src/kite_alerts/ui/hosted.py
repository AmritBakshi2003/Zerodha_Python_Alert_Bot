"""Hosted (Vercel) read-only mode — now OPT-IN only.

The dashboard was designed to run on the owner's own PC: it writes ``.env``, a
SQLite alert database, ``data/chart_watchlist.json`` and ``logs/``. A Vercel
Function is stateless and its filesystem is read-only except ``/tmp``, so those
writes can be unavailable there.

This module used to auto-detect hosting from Vercel's environment variables and
turn every mutating route into a ``403 hosted_read_only``. Per the owner's
decision, hosted/demo mode is now **opt-in**: the platform variables no longer
switch it on, so a deployment runs the full app (all pages, all routes) unless
``KITE_ALERTS_HOSTED=1`` is set explicitly.

Host-trust is separate: ``ui.security.is_hosted_deployment`` still accepts
Vercel's own host names, so the full app remains reachable on the public URL.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping

#: Manual, opt-in switch: ``1`` turns the read-only demo on, ``0`` leaves the
#: full app running. Nothing else enables it.
HOSTED_OVERRIDE_ENV = "KITE_ALERTS_HOSTED"

#: Platform variables are deliberately NOT used to detect demo mode any more:
#: they only tell ``ui.security`` which Host headers to trust. Kept here as a
#: documented list so the two concepts are not confused.
HOSTED_ENV_VARS = ("VERCEL", "VERCEL_ENV", "VERCEL_URL")

HOSTED_READ_ONLY_MESSAGE = (
    "This is a read-only demo deployment. Run the dashboard on your own PC to "
    "change settings, connect Zerodha or send alerts."
)

STORAGE_UNAVAILABLE_MESSAGE = (
    "The dashboard could not write to its storage on this deployment, so nothing "
    "was changed. Run the dashboard on your own PC to save settings or the "
    "watchlist."
)

INTERNAL_ERROR_MESSAGE = (
    "The dashboard hit an unexpected error. Try again; if it keeps happening, "
    "give the request id to whoever runs this deployment."
)


class HostedReadOnlyError(Exception):
    """Raised by the write guard when a mutating route is called in hosted mode."""


def is_hosted(environ: Mapping[str, str] | None = None) -> bool:
    """True only when ``KITE_ALERTS_HOSTED`` explicitly opts into the demo.

    Vercel's ``VERCEL``/``VERCEL_ENV``/``VERCEL_URL`` variables are ignored here;
    they are used by the host-trust check in ``ui.security`` instead. A hosted
    deployment therefore runs the **full app** by default, and the read-only demo
    can be switched on deliberately if the owner wants it back.
    """
    env = os.environ if environ is None else environ
    override = str(env.get(HOSTED_OVERRIDE_ENV, "") or "").strip().lower()
    return override not in {"", "0", "false", "no", "off"}


def write_guard(hosted: bool) -> Callable[[], None]:
    """Build the dependency that refuses every mutating route in hosted mode."""

    def _guard() -> None:
        if hosted:
            raise HostedReadOnlyError(HOSTED_READ_ONLY_MESSAGE)

    return _guard


__all__ = [
    "HOSTED_ENV_VARS",
    "HOSTED_OVERRIDE_ENV",
    "HOSTED_READ_ONLY_MESSAGE",
    "INTERNAL_ERROR_MESSAGE",
    "STORAGE_UNAVAILABLE_MESSAGE",
    "HostedReadOnlyError",
    "is_hosted",
    "write_guard",
]

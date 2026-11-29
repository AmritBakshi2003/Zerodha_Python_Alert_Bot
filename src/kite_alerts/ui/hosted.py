"""Hosted (Vercel) read-only mode.

The dashboard was designed to run on the owner's own PC: it writes ``.env``, a
SQLite alert database, ``data/chart_watchlist.json`` and ``logs/``. A Vercel
Function is stateless and its filesystem is read-only except ``/tmp``, so those
writes are the source of the bare ``500 Internal Server Error`` the owner saw.

This module is the single place that answers "is this a hosted deployment?" and
the single guard that turns every mutating route into a clear ``403`` there.
Local behaviour is unchanged: with no hosting variable set, ``is_hosted`` is
false and every route works exactly as before.

The hosted mode is deliberately *read-only*, not "writable into /tmp": settings
and tokens saved into an ephemeral instance would silently disappear, and a
demo deployment must never claim to connect a real Zerodha account.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping

#: Manual switch: ``1`` forces hosted mode, ``0`` forces it off. It overrides the
#: platform variables, which is what the browser tests and a local rehearsal use.
HOSTED_OVERRIDE_ENV = "KITE_ALERTS_HOSTED"

#: Vercel sets at least one of these in every Function invocation.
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
    """True when this process runs inside a hosted deployment.

    ``KITE_ALERTS_HOSTED=0`` (or ``false``/``no``/``off``) forces the answer to
    false even when Vercel variables are present, so a test or a local rehearsal
    can opt out. ``KITE_ALERTS_HOSTED=1`` forces it on.
    """
    env = os.environ if environ is None else environ
    override = str(env.get(HOSTED_OVERRIDE_ENV, "") or "").strip().lower()
    if override in {"0", "false", "no", "off"}:
        return False
    if override in {"1", "true", "yes", "on"}:
        return True
    return any(bool(env.get(name)) for name in HOSTED_ENV_VARS)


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

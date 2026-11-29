"""ASGI entrypoint for Vercel's Python builder.

Vercel looks for a module-level ``app`` object in one of a handful of root-level
files (see ``tool.vercel.entrypoint`` in its docs). This module supplies that
object by wiring the same production context and app factory the local CLI uses.

The dashboard's DNS-rebinding guard stays on: ``ui.security.SecurityMiddleware``
still refuses an unexpected ``Host`` header. A hosted deployment is trusted
because ``vercel.json`` ships the static assets and Vercel exposes the host names
it serves this build from (``VERCEL_URL`` and friends), which the middleware
accepts. A local run is untouched and remains loopback-only.

The deployment runs the **full app** by default (no shared credentials, no bot
process and no persistent database are bundled). The read-only demo mode is an
explicit opt-in via ``KITE_ALERTS_HOSTED=1``; it hides the writable surfaces and
returns ``403 hosted_read_only`` for mutations. Alerts-only remains enforced in
both modes: no order API exists anywhere in the package.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Vercel's Python runtime puts the project root on sys.path but does not
# necessarily install this package (it uses a src/ layout). Make the entrypoint
# self-contained so `import kite_alerts` works on Vercel as well as locally.
_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from kite_alerts.ui.app import build_context, create_app  # noqa: E402

app = create_app(build_context())

# Vercel's Python builder looks for the module-level ``app`` (see
# ``[tool.vercel] entrypoint`` in pyproject.toml). Importing this module therefore
# builds a real, fully-wired application; ``hosted`` is detected from the
# platform's own environment variables inside ``build_context``.
__all__ = ["app"]

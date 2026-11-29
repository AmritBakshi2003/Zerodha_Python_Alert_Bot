#!/usr/bin/env python3
"""Probe a hosted (read-only) deployment over HTTP -- no Vercel CLI, no login.

``scripts/smoke_hosted.py`` needs a real deployment URL. This script is the
half that runs against *anything*: a Vercel preview URL, a local
``build_context(hosted=True)`` server, or ``asgi:app`` served by uvicorn.

    py -3 scripts/probe_hosted.py https://your-deployment.vercel.app
    py -3 scripts/probe_hosted.py http://127.0.0.1:8765 --expect-off

What it proves, in one pass:

* ``GET /healthz`` answers ``200`` with ``ok: true`` and a ``hosted`` flag;
* ``GET /api/about`` reports ``hosted: true`` (or ``false`` with ``--expect-off``);
* ``GET /`` serves HTML and never a bare 500;
* every mutating route answers ``403 hosted_read_only`` (skipped with
  ``--expect-off``, because a local run is meant to be writable);
* no response echoes a secret marker (API key, access token, ``.env`` contents).

Exit code 0 means every check passed. The output names the failing check and
never prints a response body, a header or a URL with a query string.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MUTATING_ROUTES: tuple[tuple[str, str], ...] = (
    ("PUT", "/api/settings"),
    ("POST", "/api/chart/watchlist"),
    ("POST", "/api/test-alert"),
    ("POST", "/api/kite/login"),
    ("POST", "/api/notifications/telegram/chat-id"),
    ("GET", "/kite/start"),
)

SECRET_MARKERS = ("api_secret", "access_token", "kite_api_key", "user_id=")


class ProbeError(RuntimeError):
    """One check failed; the message is safe to print."""


def _get(
    base: str, path: str, *, method: str = "GET", body: bytes | None = None
) -> tuple[int, str]:
    request = Request(
        base.rstrip("/") + path,
        data=body,
        method=method,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def _json(status: int, text: str, label: str) -> dict[str, Any]:
    if status >= 500:
        raise ProbeError(f"{label}: server error {status}")
    try:
        payload = json.loads(text)
    except ValueError:
        raise ProbeError(f"{label}: expected JSON, got {status}") from None
    if not isinstance(payload, dict):
        raise ProbeError(f"{label}: expected a JSON object")
    return payload


def _no_secrets(text: str, label: str) -> None:
    lowered = text.lower()
    for marker in SECRET_MARKERS:
        if marker in lowered:
            raise ProbeError(f"{label}: response contains the marker {marker!r}")


def probe(base: str, *, expect_hosted: bool) -> list[str]:
    checks: list[str] = []

    status, text = _get(base, "/healthz")
    health = _json(status, text, "/healthz")
    if status != 200 or health.get("ok") is not True:
        raise ProbeError("/healthz: did not report ok")
    if not isinstance(health.get("hosted"), bool):
        raise ProbeError("/healthz: missing the hosted flag")
    _no_secrets(text, "/healthz")
    checks.append(f"/healthz ok (hosted={health['hosted']})")

    status, text = _get(base, "/api/about")
    about = _json(status, text, "/api/about")
    if bool(about.get("hosted")) is not expect_hosted:
        raise ProbeError(f"/api/about: hosted={about.get('hosted')!r}, expected {expect_hosted}")
    _no_secrets(text, "/api/about")
    checks.append(f"/api/about hosted={about.get('hosted')}")

    status, text = _get(base, "/")
    if status != 200 or "<html" not in text.lower():
        raise ProbeError(f"/: expected the dashboard HTML, got {status}")
    _no_secrets(text, "/")
    checks.append("/ serves the dashboard HTML")

    if expect_hosted:
        for method, path in MUTATING_ROUTES:
            status, text = _get(base, path, method=method, body=b"{}")
            payload = _json(status, text, path)
            if status != 403 or payload.get("code") != "hosted_read_only":
                raise ProbeError(f"{method} {path}: expected 403 hosted_read_only, got {status}")
            if payload.get("ok") is not False:
                raise ProbeError(f"{method} {path}: ok must be false")
            _no_secrets(text, path)
        checks.append(f"all {len(MUTATING_ROUTES)} mutating routes are read-only")

    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="deployment root, e.g. https://app.vercel.app")
    parser.add_argument(
        "--expect-off",
        action="store_true",
        help="assert the deployment is *not* hosted (a writable local run)",
    )
    args = parser.parse_args(argv)

    try:
        checks = probe(args.base_url, expect_hosted=not args.expect_off)
    except (ProbeError, URLError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    for line in checks:
        print(f"ok  {line}")
    print(f"PASS: {len(checks)} checks against the deployment")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

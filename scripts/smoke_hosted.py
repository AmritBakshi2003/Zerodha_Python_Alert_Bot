#!/usr/bin/env python3
"""End-to-end smoke test for a *deployed* hosted dashboard (H1 / CP6).

``scripts/probe_hosted.py`` answers "is the deployment behaving?". This script
answers "does the whole product path still work for a visitor?", by driving the
real app in-process with ``build_context(hosted=True)``:

1. the read-only banner is served and the app reports ``hosted: true``;
2. the chart defaults to the offline ``demo`` replay and serves real candles;
3. every mutating route is refused with a JSON 403 ``hosted_read_only``;
4. an unwritable storage path answers a JSON 503 ``storage_unavailable``
   (the failure that produced the original bare 500).

    py -3 scripts/smoke_hosted.py
    py -3 scripts/smoke_hosted.py --base-url http://127.0.0.1:8765

It starts no server and opens no socket, so it is safe to run anywhere. Exit
code 0 means every step passed.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from kite_alerts.ui.app import build_context, create_app

MUTATING: tuple[tuple[str, str], ...] = (
    ("PUT", "/api/settings"),
    ("POST", "/api/chart/watchlist"),
    ("DELETE", "/api/chart/watchlist"),
    ("POST", "/api/test-alert"),
    ("POST", "/api/kite/login"),
    ("POST", "/api/kite/manual-token"),
    ("POST", "/api/kite/disconnect"),
    ("POST", "/api/notifications/telegram/chat-id"),
    ("GET", "/kite/start"),
    ("GET", "/callback"),
    ("POST", "/api/kite/simulate/disconnect"),
    ("POST", "/api/kite/simulate/token-expiry"),
    ("POST", "/api/kite/simulate/reconnect"),
)

#: Written under ``--base-url``'s temporary directory only; never the repo.
BODY: dict[str, Any] = {"values": {}, "source": "demo", "symbol": "DEMO:FUT"}


class SmokeError(RuntimeError):
    """One product-path step failed; the message is safe to print."""


def _client(tmp: Path, *, hosted: bool) -> TestClient:
    context = build_context(
        env_file=tmp / ".env",
        db_path=tmp / "alerts.db",
        hosted=hosted,
    )
    client = TestClient(create_app(context), base_url="http://127.0.0.1:8765")
    return client


def _csrf_token(client: TestClient) -> tuple[str, str]:
    """Same-session CSRF pair the browser sends (HttpOnly cookie + header)."""
    response = client.get("/api/about")
    token = response.json().get("csrf_token") or ""
    cookie = response.headers.get("set-cookie") or ""
    value = token
    for part in cookie.split(";"):
        if part.strip().lower().startswith("kite_alerts_csrf="):
            value = part.split("=", 1)[1]
    return token, value


def _mutating(client: TestClient) -> list[tuple[tuple[str, str], dict[str, Any]]]:
    token, cookie_value = _csrf_token(client)
    headers = {
        "Cookie": f"kite_alerts_csrf={cookie_value}",
        "X-Kite-Alerts-CSRF": token,
    }
    results: list[tuple[tuple[str, str], dict[str, Any]]] = []
    for method, path in MUTATING:
        response = client.request(
            method,
            path,
            json=BODY,
            headers=headers,
        )
        results.append(((method, path), {"status": response.status_code, "body": response.json()}))
    return results


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


def smoke(base_url: str | None) -> list[str]:
    steps: list[str] = []
    with tempfile.TemporaryDirectory(prefix="kite-alerts-smoke-") as raw:
        tmp = Path(raw)
        client = _client(tmp, hosted=True)

        about = client.get("/api/about").json()
        _check(about.get("hosted") is True, "/api/about did not report hosted=true")
        steps.append("/api/about reports hosted mode")

        page = client.get("/")
        _check(page.status_code == 200, f"/ answered {page.status_code}")
        _check('id="hosted-banner"' in page.text, "/ did not serve the read-only banner")
        steps.append("/ serves the dashboard with the read-only banner")

        health = client.get("/healthz").json()
        _check(health.get("ok") is True, "/healthz did not report ok")
        steps.append("/healthz answers ok")

        candles = client.get(
            "/api/chart/candles", params={"source": "demo", "symbol": "DEMO:FUT", "interval": 5}
        )
        _check(candles.status_code == 200, f"/api/chart/candles answered {candles.status_code}")
        payload = candles.json()
        _check(bool(payload.get("candles")), "the demo replay returned no candles")
        _check(payload.get("badge") == "DEMO", f"demo chart badge was {payload.get('badge')!r}")
        steps.append(f"demo chart served {len(payload['candles'])} candles with the DEMO badge")

        refused: list[str] = []
        for key, result in _mutating(client):
            method, path = key
            _check(result["status"] == 403, f"{method} {path} answered {result['status']}")
            _check(
                result["body"].get("code") == "hosted_read_only",
                f"{method} {path}: {result['body'].get('code')!r}",
            )
            _check(result["body"].get("ok") is False, f"{method} {path}: ok must be false")
            refused.append(f"{method} {path}")
        steps.append(f"all {len(MUTATING)} mutating routes refused with hosted_read_only")

        blocked = tmp / "blocked"
        blocked.write_text("a file, not a directory", encoding="utf-8")
        readonly = build_context(env_file=blocked / ".env", db_path=tmp / "alerts.db", hosted=False)
        blocked_client = TestClient(
            create_app(readonly), base_url="http://127.0.0.1:8765", raise_server_exceptions=False
        )
        saved_token, saved_cookie = _csrf_token(blocked_client)
        saved = blocked_client.put(
            "/api/settings",
            json={"values": {"SYMBOLS": "NSE:TEST"}},
            headers={
                "Cookie": f"kite_alerts_csrf={saved_cookie}",
                "X-Kite-Alerts-CSRF": saved_token,
            },
        )
        _check(saved.status_code == 503, f"unwritable settings answered {saved.status_code}")
        _check(
            saved.json().get("code") == "storage_unavailable",
            f"unwritable settings: {saved.json().get('code')!r}",
        )
        steps.append("an unwritable .env answers 503 storage_unavailable, not a bare 500")

    if base_url:
        steps.append(f"target recorded: {base_url} (probe it with scripts/probe_hosted.py)")
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=None,
        help="optional deployment root to record in the output (never contacted here)",
    )
    args = parser.parse_args(argv)

    try:
        steps = smoke(args.base_url)
    except SmokeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    for line in steps:
        print(f"ok  {line}")
    print(f"PASS: {len(steps)} hosted smoke steps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

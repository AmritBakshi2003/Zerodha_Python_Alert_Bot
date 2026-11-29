"""Hosted (Vercel) read-only mode and storage-failure handling (H1).

These tests were written against ``main`` before the fix and fail there:

* every mutating route answers 200/303/CSRF-403 instead of a JSON 403
  ``hosted_read_only``;
* an unwritable ``.env``/watchlist path escapes as a bare 500;
* ``/`` still returns 200 with a fallback page when the static bundle is
  missing;
* ``/healthz`` does not exist;
* the CSRF cookie is never ``Secure`` on an HTTPS request;
* the unexpected-host message does not name ``KITE_ALERTS_ALLOWED_HOSTS``.

Run only this file with::

    py -3 -m pytest tests/unit/test_hosted_mode.py -q
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kite_alerts.ui import app as app_module
from kite_alerts.ui.app import build_context, create_app
from kite_alerts.ui.hosted import is_hosted
from kite_alerts.ui.routes import shared as routes_shared
from unit.ui_support import BASE_URL, DashboardClient

ROOT = Path(__file__).resolve().parents[2]

#: Every route that changes state (or starts a login) must be refused when the
#: deployment is read-only. ``/api/settings/check`` and ``/api/practice/check``
#: are deliberately absent: they validate/read only and the demo needs them.
MUTATING_ROUTES: tuple[tuple[str, str], ...] = (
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

READ_ONLY_ROUTES: tuple[str, ...] = (
    "/",
    "/api/about",
    "/api/about.paths",
    "/api/status",
    "/api/alerts/recent",
    "/api/alerts/history",
    "/api/demo/timeline",
    "/api/settings",
    "/api/data-sources",
    "/api/chart/clock",
    "/api/chart/feed-status",
    "/api/chart/watchlist?source=demo",
    "/api/chart/candles?source=demo&symbol=DEMO:FUT&interval=5",
)


@pytest.fixture
def hosted_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A deployment that declares itself hosted, as Vercel does."""
    monkeypatch.setenv("KITE_ALERTS_HOSTED", "1")
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)


def _context(tmp_path: Path):
    return build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")


def _client(tmp_path: Path, *, raise_server_exceptions: bool = True) -> TestClient:
    return TestClient(
        create_app(_context(tmp_path)),
        base_url=BASE_URL,
        raise_server_exceptions=raise_server_exceptions,
    )


# --------------------------------------------------------------------------- T1
def test_t1_every_mutating_route_is_refused_in_hosted_mode(
    hosted_env: None, tmp_path: Path
) -> None:
    client = _client(tmp_path)
    body = {"values": {}, "source": "nse_delayed", "symbol": "NSE:INFY", "request_token": ""}
    for method, path in MUTATING_ROUTES:
        response = client.request(method, path, json=body)
        assert response.status_code == 403, (method, path, response.status_code, response.text)
        payload = response.json()
        assert payload.get("ok") is False, (method, path, payload)
        assert payload.get("code") == "hosted_read_only", (method, path, payload)
        assert "read-only demo deployment" in str(payload.get("message", "")).lower()


def test_t1_read_only_routes_still_work_in_hosted_mode(hosted_env: None, tmp_path: Path) -> None:
    client = _client(tmp_path)
    for path in READ_ONLY_ROUTES:
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code, response.text)
    about = client.get("/api/about").json()
    assert about["hosted"] is True


def test_t1_practice_check_still_works_in_hosted_mode(hosted_env: None, tmp_path: Path) -> None:
    client = DashboardClient(create_app(_context(tmp_path)), base_url=BASE_URL)
    response = client.post("/api/practice/check", json={})
    assert response.status_code == 200
    assert response.json()["demo"] is True


# --------------------------------------------------------------------------- T2
def test_t2_unwritable_settings_returns_json_503(tmp_path: Path) -> None:
    """A real filesystem failure (parent is a file), not a mocked one."""
    blocked = tmp_path / "blocked"
    blocked.write_text("this is a file, not a directory", encoding="utf-8")
    context = build_context(env_file=blocked / ".env", db_path=tmp_path / "alerts.db")
    client = DashboardClient(create_app(context), base_url=BASE_URL, raise_server_exceptions=False)
    response = client.put("/api/settings", json={"values": {"SYMBOLS": "NSE:TEST"}})
    assert response.status_code == 503, response.text
    payload = response.json()
    assert payload.get("ok") is False
    assert payload.get("code") == "storage_unavailable"
    assert "storage" in str(payload.get("message", "")).lower()


def test_t2_unwritable_watchlist_returns_json_503(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("this is a file, not a directory", encoding="utf-8")
    context = build_context(env_file=blocked / ".env", db_path=tmp_path / "alerts.db")
    client = DashboardClient(create_app(context), base_url=BASE_URL, raise_server_exceptions=False)
    response = client.post(
        "/api/chart/watchlist",
        json={"source": "nse_delayed", "symbol": "NSE:INFY"},
    )
    assert response.status_code == 503, response.text
    assert response.json().get("code") == "storage_unavailable"


# --------------------------------------------------------------------------- T4
class _FakeFeedController:
    def __init__(self) -> None:
        self.calls = 0

    def ensure_started(self, symbols: object = None) -> bool:
        self.calls += 1
        return True


class _FakeFeed:
    def __init__(self) -> None:
        self.stops = 0

    def stop(self) -> None:
        self.stops += 1


def test_t4_hosted_lifespan_starts_nothing(hosted_env: None, tmp_path: Path) -> None:
    context = _context(tmp_path)
    controller = _FakeFeedController()
    feed = _FakeFeed()
    context.feed_controller = controller
    context.feed = feed
    app = create_app(context)

    before_threads = {thread.name for thread in threading.enumerate()}
    before_files = {entry.name for entry in tmp_path.iterdir()}

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run_lifespan())

    assert controller.calls == 0
    assert feed.stops == 0
    assert {thread.name for thread in threading.enumerate()} == before_threads
    assert {entry.name for entry in tmp_path.iterdir()} == before_files


# --------------------------------------------------------------------------- T5
def test_t5_missing_static_bundle_returns_503_not_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_shared, "INDEX_FILE", tmp_path / "missing.html")
    monkeypatch.setattr(app_module, "STATIC_DIR", tmp_path / "missing-static")
    client = _client(tmp_path)

    page = client.get("/")
    assert page.status_code == 503, page.text
    assert "text/html" in page.headers["content-type"]
    assert "assets" in page.text.lower() or "static" in page.text.lower()

    assert client.get("/api/about").status_code == 200
    assert client.get("/static/app.js").status_code == 404


# --------------------------------------------------------------------------- T6
def test_t6_healthz_is_cheap_and_secret_free(tmp_path: Path) -> None:
    client = _client(tmp_path)
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["version"]
    assert isinstance(payload["hosted"], bool)
    assert payload["python"]
    assert "token" not in json.dumps(payload).lower()
    assert "secret" not in json.dumps(payload).lower()


# --------------------------------------------------------------------------- T7
def test_t7_csrf_cookie_is_secure_on_https(tmp_path: Path) -> None:
    client = TestClient(create_app(_context(tmp_path)), base_url="https://127.0.0.1:8765")
    response = client.get("/api/about")
    cookie = response.headers.get("set-cookie", "")
    assert "kite_alerts_csrf=" in cookie
    assert "Secure" in cookie


def test_t7_csrf_cookie_is_secure_behind_a_proxy(tmp_path: Path) -> None:
    client = TestClient(create_app(_context(tmp_path)), base_url="http://127.0.0.1:8765")
    response = client.get("/api/about", headers={"X-Forwarded-Proto": "https"})
    cookie = response.headers.get("set-cookie", "")
    assert "kite_alerts_csrf=" in cookie
    assert "Secure" in cookie


# --------------------------------------------------------------------------- T8
def test_t8_unexpected_host_names_the_allow_list_variable(tmp_path: Path) -> None:
    client = TestClient(create_app(_context(tmp_path)), base_url="https://evil.example.com")
    response = client.get("/")
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "unexpected host name" in detail.lower()
    assert "KITE_ALERTS_ALLOWED_HOSTS" in detail


# --------------------------------------------------------------------------- T3
def test_t3_entrypoint_imports_without_kiteconnect_twisted_autobahn(tmp_path: Path) -> None:
    """The hosted bundle may omit the trading SDK; the dashboard must still import."""
    script = (
        "import sys\n"
        "BLOCKED = {'kiteconnect', 'twisted', 'autobahn'}\n"
        "class Block:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname.split('.')[0] in BLOCKED:\n"
        "            raise ImportError(fullname + ' is not installed in this bundle')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "import asgi\n"
        "print(type(asgi.app).__name__)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["KITE_ALERTS_HOSTED"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "FastAPI" in result.stdout


def test_t3_hosted_requirements_exclude_the_trading_sdk() -> None:
    hosted = ROOT / "requirements-hosted.txt"
    assert hosted.is_file(), "requirements-hosted.txt is missing"
    text = hosted.read_text(encoding="utf-8")
    packages = {
        line.strip().split(">=")[0].split("<")[0].lower()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert "kiteconnect" not in packages
    assert {"fastapi", "uvicorn", "pandas", "yfinance"} <= packages


# --------------------------------------------------------------------------- H2 (fix phase)
# --------------------------------------------------------------------------- H5 (opt-in demo)
def test_h5_hosted_mode_is_opt_in_not_platform_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Vercel variables alone must NOT turn the full app into the read-only demo."""
    monkeypatch.delenv("KITE_ALERTS_HOSTED", raising=False)
    for env in (
        {"VERCEL": "1"},
        {"VERCEL_ENV": "production"},
        {"VERCEL_URL": "app.vercel.app"},
        {"VERCEL": "1", "VERCEL_ENV": "production", "VERCEL_URL": "app.vercel.app"},
    ):
        assert is_hosted(env) is False, env
    assert is_hosted({"KITE_ALERTS_HOSTED": "1"}) is True


def test_h5_public_deployment_runs_the_full_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With Vercel vars set but no override, all pages and mutations are available."""
    monkeypatch.delenv("KITE_ALERTS_HOSTED", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_ENV", "production")
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    assert context.hosted is False

    client = DashboardClient(create_app(context), base_url=BASE_URL)
    about = client.get("/api/about").json()
    assert about["hosted"] is False

    saved = client.put("/api/settings", json={"values": {"SYMBOLS": "NSE:TEST"}})
    assert saved.status_code == 200, saved.text
    assert saved.json().get("code") != "hosted_read_only"


def test_unhandled_error_in_hosted_mode_returns_the_hosted_aware_payload(
    tmp_path: Path,
) -> None:
    """An unhandled exception must not leak the framework default error body.

    H2 regression contract for the live 500: inside a hosted deployment an
    unhandled error has to come back as the hosted-aware JSON envelope
    (``ok=false``, ``code="internal_error"``, message, ``request_id``) with
    status 500 — never the bare framework default.
    """
    from fastapi import APIRouter

    failing = APIRouter()

    @failing.get("/boom")
    def boom() -> dict[str, object]:
        raise RuntimeError("boom")

    app = create_app(_context(tmp_path))
    app.include_router(failing, prefix="/api/_h2_check")
    client = TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)

    response = client.get("/api/_h2_check/boom")
    assert response.status_code == 500
    payload = response.json()
    assert payload.get("ok") is False
    assert payload.get("code") == "internal_error"
    assert "unexpected error" in str(payload.get("message", "")).lower()
    assert isinstance(payload.get("request_id"), str)
    assert payload["request_id"]

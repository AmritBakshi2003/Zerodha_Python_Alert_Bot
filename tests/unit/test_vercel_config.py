"""Vercel project configuration must stay consistent with the hosted mode (H1).

The hosted deployment is only as good as its config: the entrypoint, the Python
version, the files that get bundled and the smaller dependency set. These tests
read the real files (no network, no Vercel CLI) so a config edit that would
silently break the deployed dashboard fails in CI instead.
"""

from __future__ import annotations

import json
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 has no stdlib tomllib; use the backport.
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[2]


def _vercel_config() -> dict:
    return json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))


def _pyproject() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


class TestVercelConfig:
    def test_the_entrypoint_points_at_the_root_asgi_module(self) -> None:
        pyproject = _pyproject()
        assert pyproject["tool"]["vercel"]["entrypoint"] == "asgi:app"
        assert (ROOT / "asgi.py").is_file()

    def test_the_python_version_is_pinned_to_one_the_package_supports(self) -> None:
        version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        assert version == "3.12"
        assert (ROOT / ".gitignore").read_text(encoding="utf-8").count("!.python-version") == 1
        classifiers = _pyproject()["project"]["classifiers"]
        assert f"Programming Language :: Python :: {version}" in classifiers

    def test_pyproject_main_dependencies_cover_the_asgi_runtime(self) -> None:
        """Vercel installs from [project.dependencies] only, never the `ui` extra.

        Build log (dpl_EuzcoUGGAPum3fbadCEaxsZAxP5f):
        "Installing required dependencies from pyproject.toml..." -> cold-start
        ModuleNotFoundError: fastapi -> 500 FUNCTION_INVOCATION_FAILED on every path.
        """
        deps = _pyproject()["project"]["dependencies"]
        names = {
            str(dep).split(">=")[0].split("<")[0].split("=")[0].strip().lower() for dep in deps
        }
        for package in ("fastapi", "uvicorn", "yfinance", "httpx"):
            assert package in names, f"{package} missing from [project.dependencies]"

    def test_pyproject_main_dependencies_cover_the_news_worker(self) -> None:
        """Vercel's cold start imports news.worker, which needs aiohttp + feedparser.

        Runtime log (Nov 30 2026): ``asgi.py`` -> ``ui/app.py`` ->
        ``news/worker.py`` raised ``ModuleNotFoundError: No module named
        'aiohttp'`` -> 500 FUNCTION_INVOCATION_FAILED on every path. The flat
        requirements files already listed both packages, but Vercel installs
        ONLY ``[project.dependencies]`` (see H3), where they were missing.
        """
        deps = _pyproject()["project"]["dependencies"]
        names = {
            str(dep).split(">=")[0].split("<")[0].split("=")[0].strip().lower() for dep in deps
        }
        for package in ("aiohttp", "feedparser"):
            assert package in names, f"{package} missing from [project.dependencies]"

    def test_the_static_bundle_and_config_are_shipped_but_tests_are_not(self) -> None:
        function = _vercel_config()["functions"]["asgi.py"]
        includes = function["includeFiles"]
        assert "src/kite_alerts/ui/static/**" in includes
        assert "config/**" in includes
        excludes = function["excludeFiles"]
        for path in ("tests/**", "scripts/**", ".env", "data/**", "logs/**"):
            assert path in excludes, path
        # The hosted bundle never ships an alert database or a real .env.
        assert "*.db" in excludes

    def test_the_hosted_requirements_file_is_the_smaller_set(self) -> None:
        hosted = (ROOT / "requirements-hosted.txt").read_text(encoding="utf-8")
        full = (ROOT / "requirements.txt").read_text(encoding="utf-8")

        def packages(text: str) -> set[str]:
            return {
                line.strip().split(">=")[0].split("<")[0].lower()
                for line in text.splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            }

        assert "kiteconnect" in packages(full)
        assert "kiteconnect" not in packages(hosted)
        # Both must install the ASGI runtime, or the deployed app cannot import.
        assert {"fastapi", "uvicorn", "pandas", "yfinance"} <= packages(hosted)

    def test_the_hosted_bundle_carries_no_local_credentials(self) -> None:
        """The bundled files must not include a real .env or an alert database."""
        includes = " ".join(_vercel_config()["functions"]["asgi.py"]["includeFiles"])
        assert ".env" not in includes
        assert "alerts.db" not in includes


class TestHostedHealthContract:
    """The contract the platform's health check relies on."""

    def test_healthz_needs_no_auth_and_no_body(self, tmp_path: Path) -> None:
        from fastapi.testclient import TestClient

        from kite_alerts.ui.app import build_context, create_app
        from unit.ui_support import BASE_URL

        client = TestClient(
            create_app(build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")),
            base_url=BASE_URL,
        )
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.text.count("{") == 1  # a single small JSON object

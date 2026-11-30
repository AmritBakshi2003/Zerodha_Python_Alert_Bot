"""N3: news API and UI wiring."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from kite_alerts.ui.app import build_context, create_app
from unit.ui_support import BASE_URL, DashboardClient

STATIC = Path("src/kite_alerts/ui/static")


class TestNewsRoutes:
    def test_news_and_keyword_endpoints(self, tmp_path) -> None:
        context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
        with DashboardClient(create_app(context), base_url=BASE_URL) as client:
            assert client.get("/api/news").json()["items"] == []
            payload = client.post(
                "/api/news/keywords", json={"keyword": "rally", "ticker": "NSE:NIFTY 50"}
            )
            assert payload.status_code == 200, payload.text
            keywords = client.get("/api/news/keywords").json()["items"]
            # A fresh store is preloaded with curated defaults, so assert the
            # rule under test by value rather than by absolute list length.
            assert any(row["keyword"] == "rally" for row in keywords)
            keyword_id = next(row["id"] for row in keywords if row["keyword"] == "rally")
            updated = client.put(
                f"/api/news/keywords/{keyword_id}",
                json={"keyword": "breakout", "enabled": False},
            )
            assert updated.status_code == 200
            assert updated.json()["item"]["keyword"] == "breakout"
            assert client.delete(f"/api/news/keywords/{keyword_id}").status_code == 200
            remaining = client.get("/api/news/keywords").json()["items"]
            assert all(row["id"] != keyword_id for row in remaining)
        if context.news_store is not None:
            context.news_store.close()


class TestNewsUI:
    def test_dashboard_has_news_section_with_tabs(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        assert 'id="page-dashboard"' in html
        assert 'id="news-india"' in html
        assert 'id="news-world"' in html

    def test_app_renders_news_cards(self) -> None:
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        assert "renderNews" in app
        assert "/api/news?" in app
        assert "trust" in app.lower()

    def test_settings_has_live_keyword_editor(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        js = (STATIC / "settings.js").read_text(encoding="utf-8")
        assert 'id="news-keyword-form"' in html
        assert "/api/news/keywords" in js


def test_testclient_unused(tmp_path) -> None:
    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    with TestClient(create_app(context), base_url=BASE_URL) as client:
        assert client.get("/healthz").status_code == 200

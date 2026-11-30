"""UI truth: compact selectable keyword chips and a richer default rule set."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "kite_alerts" / "ui" / "static"


def test_keywords_render_as_inline_selectable_chips() -> None:
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert '"news-keyword-pick"' in js
    assert "selectedKeywordIds" in js
    assert "bulkKeyword" in js
    assert 'make("button", "button button-quiet button-small", "Delete")' not in js
    assert (
        ".news-keyword-list { list-style: none; margin: 0.8rem 0 0; padding: 0; display: flex;"
        in css
    )


def test_settings_exposes_bulk_actions() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for control in ("news-keywords-enable-all", "news-keywords-disable", "news-keywords-delete"):
        assert f'id="{control}"' in html
    assert ">Enable all</button>" in html
    assert "Enable selected" not in html
    assert 'id="news-keyword-count"' in html


def test_active_keywords_are_selected_by_default() -> None:
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    assert "pick.checked = Boolean(item.enabled);" in js
    assert "allKeywordIds" in js
    assert 'action === "enable" ? allKeywordIds() : selectedKeywordIds()' in js
    assert '"No keywords to enable."' in js


def test_counter_reports_enabled_disabled_and_total() -> None:
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    assert '" enabled · "' in js
    assert '" disabled"' in js
    assert '" total · "' in js


def test_default_keyword_set_is_richer_and_versioned() -> None:
    from kite_alerts.news.defaults import DEFAULT_KEYWORDS, DEFAULTS_VERSION

    words = {keyword.lower() for keyword, _ in DEFAULT_KEYWORDS}
    assert {"nifty", "sensex", "rbi", "ipo", "fii", "dii", "gdp", "gold", "crude", "rupee"} <= words
    assert len(DEFAULT_KEYWORDS) >= 15
    assert DEFAULTS_VERSION >= 2


def test_existing_store_gains_new_defaults_only_once(tmp_path: Path) -> None:
    from kite_alerts.news.defaults import DEFAULTS_VERSION
    from kite_alerts.news.store import NewsStore
    from kite_alerts.ui.app import build_context

    store = NewsStore(tmp_path / "data" / "news.db")
    store.add_keyword("Nifty")
    store.close()

    context = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    store = context.news_store
    assert store is not None
    words = {row["keyword"].lower() for row in store.keywords()}
    assert {"nifty", "fii", "gdp", "gold"} <= words
    assert store.get_meta("defaults_version") == str(DEFAULTS_VERSION)

    # A user's later deletion must not be undone on the next start.
    removed = next(row["id"] for row in store.keywords() if row["keyword"] == "Nifty")
    assert store.delete_keyword(removed)
    again = build_context(env_file=tmp_path / ".env", db_path=tmp_path / "alerts.db")
    assert again.news_store is not None
    assert "nifty" not in {row["keyword"].lower() for row in again.news_store.keywords()}

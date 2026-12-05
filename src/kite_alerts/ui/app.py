"""The local FastAPI application.

API layout:

===========================  ======  ==========================================
Route                         Method  Purpose
===========================  ======  ==========================================
``/api/status``               GET     bot health + today's buy/sell counters
``/api/alerts/recent``        GET     newest alerts for the dashboard feed
``/api/alerts/history``       GET     filtered, paginated read-only history
``/api/demo/timeline``        GET     the synthetic day (candles + alerts)
``/api/demo/stream``          GET     the same replay as NDJSON events
``/api/test-alert``           POST    one TEST message, rate limited
``/api/about``                GET     version, mode, alerts-only statement
``/api/settings``             GET     field metadata, never a secret value
``/api/settings``             PUT     validate + atomic write to .env
``/api/settings/check``       POST    the same validation as config-check
``/api/kite/login``           POST    start Zerodha's own login redirect
``/callback``
``/api/kite/manual-token``    POST    fallback: paste a request_token
``/api/kite/session``         GET     connected / expired / not connected
``/api/kite/disconnect``      POST    clear the saved token
``/api/data-sources``         GET     availability + reason per source
``/api/notifications/telegram/chat-id``  POST  find the user's chat id
``/api/practice/check``       POST    replay the demo with the saved settings
===========================  ======  ==========================================

The handlers live in :mod:`kite_alerts.ui.routes` (dashboard shell, overview,
alerts, settings, kite, chart, practice); this module owns the app object, the
lifespan, the security middleware and the static mount.

The dashboard never starts or stops the bot; alerts are produced by the
``kite-alerts run`` process, which the UI only observes through its ``/health``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config.settings import Settings, load_settings
from ..core.calendar import SessionWindow
from ..core.errors import ConfigError
from ..news.defaults import DEFAULT_KEYWORDS, DEFAULTS_VERSION
from ..news.store import NewsStore
from ..news.worker import NewsWorker
from ..observability.logging import setup_logging

# Module-level flag to ensure logging is configured only once
_logging_configured = False
from ..prediction.profiles import enabled_prediction_profiles
from .alert_worker import SourceAlertWorker
from .chart.service import ChartService
from .demo_player import DemoTimeline, warm_demo_timeline
from .history import AlertHistoryReader
from .hosted import (
    HOSTED_READ_ONLY_MESSAGE,
    INTERNAL_ERROR_MESSAGE,
    STORAGE_UNAVAILABLE_MESSAGE,
    HostedReadOnlyError,
    is_hosted,
)
from .kite_connect import KiteConnectService, default_kite_factory
from .multi_source_alerts import (
    MODEL_FEED,
    SOURCE_PROFILES,
    enabled_sources,
    notify_sources,
)
from .multi_source_store import MultiSourceAlertStore
from .notifications import TelegramSetupService
from .routes import (
    alerts_router,
    chart_router,
    dashboard_router,
    kite_router,
    news_router,
    notifications_router,
    overview_router,
    practice_router,
    settings_router,
)
from .routes.shared import (
    _INDEX_FALLBACK,
    ALERTS_ONLY_STATEMENT,
    ATTRIBUTION,
    FIRST_DAY_CHECKLIST,
    INDEX_FILE,
    LICENSE_FILE,
    MODE,
    NO_SETTINGS_MESSAGE,
    NOTICE_FILE,
    STATIC_DIR,
    SettingsUpdate,
    _error,
    _ndjson,
    _practice_payload,
    _resolved_paths,
    load_index_html,
)
from .security import SecurityMiddleware
from .settings_store import SettingsStore
from .status import StatusService, http_probe
from .test_alert import NotifierFactory, TestAlertService
from .vitals import Probe as VitalsProbe
from .vitals import psutil_probe

log = logging.getLogger(__name__)

__all__ = [
    "ALERTS_ONLY_STATEMENT",
    "ATTRIBUTION",
    "FIRST_DAY_CHECKLIST",
    "INDEX_FILE",
    "LICENSE_FILE",
    "MODE",
    "NOTICE_FILE",
    "NO_SETTINGS_MESSAGE",
    "STATIC_DIR",
    "_INDEX_FALLBACK",
    "SettingsUpdate",
    "UiContext",
    "_error",
    "_ndjson",
    "_practice_payload",
    "_resolved_paths",
    "build_context",
    "create_app",
    "load_index_html",
]


@dataclass
class UiContext:
    """Everything the routes need, injectable for tests."""

    settings: Settings | None
    settings_error: str | None
    history: AlertHistoryReader
    status: StatusService
    test_alerts: TestAlertService
    demo: Callable[[], DemoTimeline] = warm_demo_timeline
    version: str = field(default=__version__)
    env_file: Path = Path(".env")
    port: int = 8765
    settings_store: SettingsStore | None = None
    kite: KiteConnectService | None = None
    telegram: TelegramSetupService | None = None
    kite_factory: Callable[[str, str], Any] = default_kite_factory
    http_get: Any = None
    chart: ChartService | None = None
    feed: Any = None
    simulator: Any = None
    simulate_kite: bool = False
    ticker_factory: Any = None
    resolver_factory: Any = None
    feed_controller: Any = None
    #: True inside a hosted (read-only) deployment. ``None`` means "detect from
    #: the environment", which keeps a local run writable by default.
    hosted: bool | None = None
    ui_alert_store: MultiSourceAlertStore | None = None
    source_alert_worker: SourceAlertWorker | None = None
    news_store: NewsStore | None = None
    news_worker: NewsWorker | None = None
    #: Sources activated at runtime from the Chart page (in addition to the
    #: persisted opt-in). In-memory by design: never persisted or notified.
    runtime_alert_sources: set[str] = field(default_factory=set)
    #: Explicit source+symbol pairs from the Chart page / watchlist. When a
    #: source has pairs, ONLY those combinations are evaluated and shown; a
    #: source with no pairs keeps its previous whole-universe behaviour.
    runtime_alert_pairs: set[tuple[str, str]] = field(default_factory=set)
    #: Host-vitals probe for ``GET /api/diagnostics/vitals``. Swapped in tests.
    vitals_probe: VitalsProbe = psutil_probe

    def _source_symbols(self, source: str) -> tuple[str, ...]:
        if source in ("crypto_showcase", "crypto_model"):
            from .chart.symbols import crypto_symbols

            return tuple(info.symbol for info in crypto_symbols())
        if source == "forex":
            from .chart.symbols import forex_symbols

            return tuple(info.symbol for info in forex_symbols())
        if source == "nse_model":
            from ..prediction.nse_model import nse_targets

            return nse_targets(self.settings)
        configured = tuple(self.settings.symbols) if self.settings else ()
        if configured:
            return configured
        from .chart.symbols import delayed_symbols

        return tuple(info.symbol for info in delayed_symbols(()))

    def resolve_alert_source(self, source: str) -> str:
        """The lane that will actually serve *source* (``nse_live`` fallback)."""
        if source == "nse_live" and self.chart is not None:
            live = self.chart.sources.get("nse_live")
            if live is None or not bool(getattr(live, "is_available", lambda: False)()):
                return "nse_delayed"
        return source

    def _pair_lane_group(self, source: str) -> set[str]:
        """Lanes that stand for the same market+symbol pair.

        ``nse_live`` and ``nse_delayed`` are two feeds for the same NSE
        candles, and :meth:`resolve_alert_source` moves a request between them
        as availability changes. The chart's opt-in is per market, not per data
        freshness, so both spellings are one logical pair and must be enabled
        and disabled together. Without this, a pair stored while the live lane
        served survived a disable that resolved to the delayed lane, and the
        next page load showed the button enabled again.
        """
        lane = self.resolve_alert_source(source)
        if {"nse_live", "nse_delayed"} & {str(source), lane}:
            return {"nse_live", "nse_delayed"}
        return {str(source), lane}

    def _forget_alert_pair(self, source: str, symbol: str) -> None:
        """Drop every stored spelling of one market+symbol pair."""
        group = self._pair_lane_group(source)
        for pair in [
            pair for pair in self.runtime_alert_pairs if pair[0] in group and pair[1] == symbol
        ]:
            self.runtime_alert_pairs.discard(pair)

    def enable_alert_pair(self, source: str, symbol: str) -> None:
        """Opt into one source+symbol combination, normalised to the serving lane."""
        cleaned = str(symbol).strip().upper()
        if not cleaned:
            return
        # Idempotent: replace any earlier spelling of this pair instead of
        # accumulating one entry per lane the feed has used.
        self._forget_alert_pair(source, cleaned)
        self.runtime_alert_pairs.add((self.resolve_alert_source(source), cleaned))

    def disable_alert_pair(self, source: str, symbol: str) -> None:
        cleaned = str(symbol).strip().upper()
        if cleaned:
            self._forget_alert_pair(source, cleaned)

    def alert_pairs(self) -> list[str]:
        """Sorted ``source:symbol`` labels for diagnostics."""
        return [f"{source}:{symbol}" for source, symbol in sorted(self.runtime_alert_pairs)]

    def in_alert_scope(self, source: str, symbol: str) -> bool:
        """Whether a stored row belongs to the opted-in source+symbol scope.

        A model lane shares the watchlist scope of the market whose candles it
        evaluates, so ``nse_model`` rows follow the ``nse_delayed`` pairs.
        Falls back to ``True`` (show all) when no pairs are explicitly enabled,
        preserving the "opt-in whole source" behaviour for history/generic UI.
        """
        if not self.runtime_alert_pairs:
            return True
        base = MODEL_FEED.get(str(source), str(source))
        return (base, str(symbol)) in self.runtime_alert_pairs

    def in_market_signals_scope(self, source: str, symbol: str) -> bool:
        """Whether a stored row belongs to the Market signals scope.

        If explicit source+symbol pairs are enabled (via the chart opt-in),
        filter by those pairs. Otherwise, fall back to source-level opt-in
        from the .env KITE_ALERTS_ALERT_SOURCES setting.
        """
        if self.runtime_alert_pairs:
            base = MODEL_FEED.get(str(source), str(source))
            return (base, str(symbol)) in self.runtime_alert_pairs
        # No explicit pairs enabled: fall back to source-level opt-in
        # (the source must be in the enabled sources from .env or runtime)
        return str(source) in self._active_market_sources()

    def _active_market_sources(self) -> set[str]:
        """Sources opted in via .env or the session's runtime toggle."""
        return {
            item
            for item in (
                *enabled_sources(settings=self.settings),
                *self.runtime_alert_sources,
            )
            if item in SOURCE_PROFILES and item != "kite_live"
        }

    def _alert_symbols(self, source: str) -> tuple[str, ...]:
        """Symbols to evaluate: explicit pairs first, full universe otherwise."""
        serving = self.resolve_alert_source(source)
        pairs = tuple(
            sorted(
                symbol for pair_source, symbol in self.runtime_alert_pairs if pair_source == serving
            )
        )
        return pairs or self._source_symbols(serving)

    def _alert_badge(self, source: str) -> str:
        """The badge the serving source has at this instant, for stored alerts."""
        if self.chart is not None:
            try:
                return str(self.chart.resolve_source(source).badge)
            except Exception:
                pass
        profile = SOURCE_PROFILES.get(source)
        return profile.badge if profile is not None else ""

    def _source_candles(self, source: str) -> dict[str, list[dict[str, Any]]]:
        if self.chart is None:
            return {}
        # Model lanes reuse the candles of their underlying market; the label
        # applied to the resulting alert still comes from the model profile.
        fetch_source = MODEL_FEED.get(source, source)
        result: dict[str, list[dict[str, Any]]] = {}
        fetch_source = MODEL_FEED.get(source, source)
        for symbol in self._alert_symbols(source):
            try:
                payload = self.chart.candles(fetch_source, symbol, interval=5, limit=80)
            except Exception:
                continue
            candles = payload.get("candles") if isinstance(payload, dict) else None
            if candles:
                result[symbol] = list(candles)
        return result

    def __post_init__(self) -> None:
        if self.hosted is None:
            self.hosted = is_hosted()
        if self.settings_store is None:
            self.settings_store = SettingsStore(self.env_file)
        if self.kite is None:
            self.kite = KiteConnectService(
                self.settings_store,
                lambda: self.settings,
                port=self.port,
                on_change=self.reload,
                kite_factory=self.kite_factory,
                feed_provider=lambda: self.feed,
            )
        else:
            self.kite.feed_provider = lambda: self.feed
        if self.telegram is None:
            kwargs: dict[str, Any] = {}
            if self.http_get is not None:
                kwargs["http_get"] = self.http_get
            self.telegram = TelegramSetupService(lambda: self.settings, **kwargs)
        if self.chart is None:
            self.chart = ChartService(
                settings_provider=lambda: self.settings,
                watchlist_path=self.env_file.parent / "data" / "chart_watchlist.json",
            )
        if self.feed is None:
            from .live_feed import LiveFeedService

            def _make_ticker(api_key: str, access_token: str) -> Any:
                if self.ticker_factory is not None:
                    return self.ticker_factory(api_key, access_token)
                from kiteconnect import KiteTicker

                return KiteTicker(api_key, access_token)

            def _make_kite_for_feed() -> Any:
                if self.settings and self.settings.kite.api_key:
                    return self.kite_factory(self.settings.kite.api_key, self.settings.kite.token)
                return None

            calendar = None
            if self.chart is not None:
                calendar = self.chart._calendar(self.settings)

            self.feed = LiveFeedService(
                ticker_factory=_make_ticker,
                kite_factory=_make_kite_for_feed,
                calendar=calendar,
                is_simulated=self.simulate_kite,
            )

        if self.chart is not None and "kite_live" in self.chart.sources:
            live_src = self.chart.sources["kite_live"]
            if hasattr(live_src, "feed_provider"):
                live_src.feed_provider = lambda: self.feed

        if (
            self.simulate_kite
            and not self.hosted
            and self.simulator is None
            and self.feed is not None
        ):
            from .simulator import KiteSimulator

            self.simulator = KiteSimulator(self.feed)
            self.simulator.start()

        if self.feed_controller is None and self.feed is not None:
            from .feed_controller import FeedController, default_resolver_factory

            self.feed_controller = FeedController(
                self.feed,
                lambda: self.settings,
                resolver_factory=self.resolver_factory or default_resolver_factory,
            )

        if self.ui_alert_store is None:
            try:
                self.ui_alert_store = MultiSourceAlertStore(
                    self.env_file.parent / "data" / "ui_alerts.db"
                )
            except OSError:
                # A hosted function has a read-only filesystem apart from /tmp.
                # Use writable scratch space there so opted-in labelled alerts
                # can still be shown (they are ephemeral by design).
                try:
                    scratch = Path(tempfile.gettempdir()) / "kite-alerts-ui" / "ui_alerts.db"
                    self.ui_alert_store = MultiSourceAlertStore(scratch)
                except OSError:
                    self.ui_alert_store = None
        self._configure_source_worker(start=False)

        if self.news_store is None:
            try:
                self.news_store = NewsStore(self.env_file.parent / "data" / "news.db")
            except OSError:
                try:
                    self.news_store = NewsStore(
                        Path(tempfile.gettempdir()) / "kite-alerts-ui" / "news.db"
                    )
                except OSError:
                    self.news_store = None
        defaults_on = str(
            os.environ.get("KITE_ALERTS_NEWS_DEFAULT_KEYWORDS", "1")
        ).strip().lower() not in {"0", "false", "no", "off"}
        if self.news_store is not None and defaults_on:
            try:
                seeded_version = int(self.news_store.get_meta("defaults_version") or "0")
            except ValueError:
                seeded_version = 0
            if seeded_version < DEFAULTS_VERSION:
                known = {row["keyword"].lower() for row in self.news_store.keywords()}
                for keyword, ticker in DEFAULT_KEYWORDS:
                    if keyword.lower() not in known:
                        self.news_store.add_keyword(keyword, ticker)
                self.news_store.set_meta("defaults_version", str(DEFAULTS_VERSION))
        if (
            self.news_worker is None
            and self.news_store is not None
            and str(os.environ.get("KITE_ALERTS_NEWS", "1")).strip().lower()
            not in {"0", "false", "no", "off"}
        ):
            self.news_worker = NewsWorker(store=self.news_store)

    # ------------------------------------------------------------- source alerts
    def _configure_source_worker(self, *, start: bool) -> None:
        """Rebuild the labelled-alert worker after a settings change.

        The worker used to be created only in ``__post_init__``, so changing
        ALERT_SOURCES in Settings had no effect until the dashboard restarted.
        """
        pair_sources = sorted({source for source, _symbol in self.runtime_alert_pairs})
        wanted = tuple(
            dict.fromkeys(
                [
                    *enabled_sources(settings=self.settings),
                    *enabled_prediction_profiles(),
                    *self.runtime_alert_sources,
                    *pair_sources,
                ]
            )
        )
        current = self.source_alert_worker.sources if self.source_alert_worker else ()
        if tuple(current) == tuple(wanted) and self.ui_alert_store is not None:
            return
        if self.source_alert_worker is not None:
            self.source_alert_worker.stop()
            self.source_alert_worker = None
        if self.ui_alert_store is None or not wanted:
            return
        worker = SourceAlertWorker(
            store=self.ui_alert_store,
            fetcher=self._source_candles,
            sources=wanted,
            source_resolver=self.resolve_alert_source,
            badge_resolver=self._alert_badge,
            notify_sources=notify_sources(settings=self.settings),
            session=(
                self.settings.session.window() if self.settings is not None else SessionWindow()
            ),
        )
        self.source_alert_worker = worker
        if start:
            worker.start()

    # ------------------------------------------------------------------ lifecycle
    def reload(self) -> None:
        """Re-read .env after a save or a successful login."""
        settings: Settings | None
        error: str | None
        try:
            settings = load_settings(self.env_file)
            error = None
        except ConfigError as exc:
            settings = None
            error = str(exc)
        self.settings = settings
        self.settings_error = error
        path = settings.db_path if settings is not None else self.history.path
        self.history = AlertHistoryReader(path, clock=self.history.clock)
        self.status.update_settings(settings)
        self.test_alerts.settings = settings
        self.test_alerts.settings_error = error
        self._configure_source_worker(start=True)
        # A saved key or a fresh token means the feed must (re)connect.
        if self.feed_controller is not None:
            self.feed_controller.reset()
            self.feed_controller.ensure_started()

    def session_status(self) -> dict[str, Any]:
        assert self.kite is not None
        return self.kite.session().as_dict()


def build_context(
    *,
    env_file: str | Path = ".env",
    db_path: str | Path | None = None,
    probe: Any | None = None,
    notifier_factory: NotifierFactory | None = None,
    port: int = 8765,
    kite_factory: Callable[[str, str], Any] = default_kite_factory,
    http_get: Any = None,
    chart: ChartService | None = None,
    feed: Any = None,
    ticker_factory: Any = None,
    simulate_kite: bool = False,
    hosted: bool | None = None,
) -> UiContext:
    """Load settings once; a broken ``.env`` must not stop the practice replay."""
    settings: Settings | None = None
    settings_error: str | None = None
    try:
        settings = load_settings(env_file)
    except ConfigError as exc:
        settings_error = str(exc)
        log.warning("dashboard started without valid settings")

    path = (
        Path(db_path)
        if db_path is not None
        else (settings.db_path if settings is not None else Path("data/kite_alerts.db"))
    )
    history = AlertHistoryReader(path)
    status = StatusService(settings, probe=probe if probe is not None else http_probe)
    service_kwargs: dict[str, Any] = {"settings_error": settings_error}
    if notifier_factory is not None:
        service_kwargs["notifier_factory"] = notifier_factory
    test_alerts = TestAlertService(settings, **service_kwargs)
    return UiContext(
        settings=settings,
        settings_error=settings_error,
        history=history,
        status=status,
        test_alerts=test_alerts,
        env_file=Path(env_file),
        port=port,
        kite_factory=kite_factory,
        http_get=http_get,
        chart=chart,
        feed=feed,
        ticker_factory=ticker_factory,
        simulate_kite=simulate_kite,
        hosted=hosted,
    )


def create_app(
    context: UiContext,
    *,
    allowed_hosts: frozenset[str] | set[str] | None = None,
) -> FastAPI:
    """Build the FastAPI app around an explicit context (no globals, easy to test).

    ``allowed_hosts`` pins the extra host names (besides loopback) that the
    security middleware accepts. ``None`` reads the environment, which is what
    the Vercel entrypoint relies on.
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # F1: nothing used to start the feed, so ``live`` was advertised but dead.
        # A hosted deployment is read-only: starting a ticker there would open a
        # websocket that Vercel cuts after 30 s and could write cache files, so
        # it starts nothing at all (H1 / T4).
        if not context.hosted and context.feed_controller is not None:
            context.feed_controller.ensure_started()
        if context.source_alert_worker is not None:
            context.source_alert_worker.start()
        news_task: asyncio.Task[None] | None = None
        if context.news_worker is not None:
            news_task = asyncio.create_task(context.news_worker.run())
        yield
        if news_task is not None:
            if context.news_worker is not None:
                context.news_worker.enabled = False
            news_task.cancel()
            with suppress(asyncio.CancelledError):
                await news_task
        if context.source_alert_worker is not None:
            context.source_alert_worker.stop()
        if not context.hosted:
            if context.simulator is not None:
                context.simulator.stop()
            if context.feed is not None:
                context.feed.stop()

        # Close context stores to release SQLite file locks (Windows temp dir compatibility)
        if context.news_store is not None:
            context.news_store.close()
        if context.ui_alert_store is not None:
            context.ui_alert_store.close()

        # Force garbage collection to release file handles on Windows
        import gc
        gc.collect()

        # Longer delay to allow Windows to release file handles before temp dir cleanup
        await asyncio.sleep(1.0)

        # Close logging handlers to release file locks (Windows compatibility)
        logging.shutdown()

    app = FastAPI(
        title="kite-alerts dashboard",
        version=context.version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    # Configure logging once per process to avoid duplicate handlers and file locking
    global _logging_configured
    if not _logging_configured:
        # Detect if log_dir would be in a temp directory (e.g., tests using TemporaryDirectory)
        # to avoid file locking issues during temp directory cleanup on Windows.
        use_file_logging = True
        if context.settings is not None:
            obs = context.settings.observability
            log_dir = obs.log_dir
            try:
                # Check if log_dir is inside the system temp directory
                temp_dir = Path(tempfile.gettempdir()).resolve()
                if log_dir.resolve().is_relative_to(temp_dir):
                    use_file_logging = False
            except (OSError, ValueError):
                pass
            setup_logging(
                level="INFO",
                log_dir=obs.log_dir if use_file_logging else None,
                json_logs=obs.log_json,
                console=not context.hosted,
            )
        else:
            setup_logging(level="INFO", console=not context.hosted)
        _logging_configured = True

    app.add_middleware(SecurityMiddleware, allowed_hosts=allowed_hosts)
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Only the safe, serialisable fields: `input` can hold raw bytes (a
        # text/plain body) or a secret the user typed, and `ctx` can hold
        # exception objects. Neither belongs in a response or a log.
        errors = [
            {
                "type": str(err.get("type", "")),
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "")),
            }
            for err in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.exception_handler(HostedReadOnlyError)
    async def hosted_read_only_handler(request: Request, exc: HostedReadOnlyError) -> JSONResponse:
        return _error(403, HOSTED_READ_ONLY_MESSAGE, "hosted_read_only")

    @app.exception_handler(OSError)
    async def storage_error_handler(request: Request, exc: OSError) -> JSONResponse:
        # A read-only bundle (Vercel) or a locked/absent data directory. Never
        # echo the path or the exception text: it can name a secret file.
        log.warning(
            "storage write failed (%s) on %s %s",
            type(exc).__name__,
            request.method,
            request.url.path,
        )
        return _error(503, STORAGE_UNAVAILABLE_MESSAGE, "storage_unavailable")

    @app.exception_handler(Exception)
    async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
        # Log the traceback (no headers, no body, no query string) so the owner
        # can find it in the Vercel runtime log; return a correlatable id only.
        request_id = uuid.uuid4().hex
        log.exception(
            "unhandled error request_id=%s on %s %s",
            request_id,
            request.method,
            request.url.path,
        )
        return JSONResponse(
            {
                "ok": False,
                "code": "internal_error",
                "message": INTERNAL_ERROR_MESSAGE,
                "request_id": request_id,
            },
            status_code=500,
        )

    app.include_router(dashboard_router())
    app.include_router(overview_router(context))
    app.include_router(alerts_router(context))
    app.include_router(settings_router(context))
    app.include_router(kite_router(context))
    app.include_router(notifications_router(context))
    app.include_router(news_router(context))
    app.include_router(chart_router(context))
    app.include_router(practice_router(context))

    return app

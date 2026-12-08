"""Chart workstation routes: candles, live ticks, clock and watchlist."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..chart.types import ChartError
from ..hosted import write_guard
from ..live_feed import SSEClient
from ..security import require_csrf_token, require_same_origin
from .shared import WatchlistSymbol, _error

if TYPE_CHECKING:
    from ..app import UiContext


def _symbol_outcomes(context: Any, symbol: str) -> tuple[int, ...]:
    """Graded win/loss outcomes for the loss-breaker guardrail.

    The history reader only exposes aggregate wins and losses, so this is the
    recent aggregate, not a time-ordered sequence; the projection panel labels
    it as such.
    """
    history = getattr(context, "history", None)
    if history is None:
        return ()
    try:
        report = history.alert_insights()
    except Exception:
        return ()
    for row in report.get("symbol_insights", []):
        if row.get("symbol") == symbol:
            wins = int(row.get("wins", 0) or 0)
            losses = int(row.get("losses", 0) or 0)
            return (1,) * wins + (0,) * losses
    return ()


def chart_router(context: UiContext) -> APIRouter:
    """Build the router for the chart workstation."""
    router = APIRouter()
    guard = write_guard(bool(context.hosted))

    def chart_guard() -> None:
        assert context.chart is not None
        if not context.chart.allow_request():
            raise HTTPException(
                status_code=429,
                detail="The chart is refreshing too often. Wait a few seconds and try again.",
            )

    def chart_failure(exc: ChartError) -> JSONResponse:
        return _error(exc.status, exc.message, exc.code, exc.retry_after)

    def _ensure_feed_for(source: str, symbol: str) -> None:
        """Selecting a live symbol is what starts/extends the ticker (F1)."""
        if source != "kite_live" or context.feed_controller is None:
            return
        spec = symbol.strip()
        context.feed_controller.ensure_started([spec] if spec else None)

    @router.get("/api/chart/symbols")
    def chart_symbols(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        refresh: bool = False,
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        if refresh:
            context.chart.clear_caches()
        try:
            return JSONResponse(context.chart.symbols_payload(source))
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/candles")
    def chart_candles(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        symbol: Annotated[str, Query(max_length=80)] = "NSE:RELIANCE",
        interval: Annotated[str, Query(max_length=8)] = "5m",
        limit: Annotated[int, Query(ge=10, le=600)] = 300,
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        _ensure_feed_for(source, symbol)
        try:
            return JSONResponse(
                context.chart.candles(
                    source,
                    symbol,
                    interval=interval,
                    limit=limit,
                )
            )
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/live")
    def chart_live(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        symbol: Annotated[str, Query(max_length=80)] = "NSE:RELIANCE",
        interval: Annotated[str, Query(max_length=8)] = "1m",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        _ensure_feed_for(source, symbol)
        try:
            return JSONResponse(context.chart.live(source, symbol, interval=interval))
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/clock")
    def chart_clock() -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        return JSONResponse(context.chart.clock_payload())

    @router.get("/api/chart/projection")
    def chart_projection(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        symbol: Annotated[str, Query(max_length=80)] = "NSE:RELIANCE",
        interval: Annotated[str, Query(max_length=8)] = "5m",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        try:
            outcomes = _symbol_outcomes(context, symbol)
            return JSONResponse(
                context.chart.projection(source, symbol, interval=interval, outcomes=outcomes)
            )
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/sectors")
    def chart_sectors(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        try:
            return JSONResponse(context.chart.sectors(source, news_store=context.news_store))
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/zone/sector-boom")
    def chart_sector_boom(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        region: Annotated[str, Query(max_length=32)] = "india",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        try:
            return JSONResponse(
                context.chart.sector_boom(
                    source,
                    region=region,
                    limit=limit,
                    news_store=context.news_store,
                )
            )
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/grid-eod")
    def chart_grid_eod(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        interval: Annotated[str, Query(max_length=8)] = "5m",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        try:
            return JSONResponse(context.chart.grid_eod(source, interval=interval))
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/insights")
    def chart_insights(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
        symbol: Annotated[str, Query(max_length=80)] = "NSE:RELIANCE",
        sector: Annotated[str, Query(max_length=40)] = "",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        resolved = context.resolve_alert_source(source)
        store = context.ui_alert_store
        rows = store.chart_alerts(resolved, symbol, limit=200) if store is not None else []
        history_report = context.history.alert_insights() if context.history is not None else {}
        try:
            return JSONResponse(
                context.chart.insights(
                    source,
                    symbol,
                    sector=sector,
                    news_store=context.news_store,
                    alert_rows=rows,
                    history_report=history_report,
                )
            )
        except ChartError as exc:
            return chart_failure(exc)

    @router.get("/api/chart/watchlist")
    def chart_watchlist(
        source: Annotated[str, Query(max_length=32)] = "nse_delayed",
    ) -> JSONResponse:
        chart_guard()
        assert context.chart is not None
        try:
            return JSONResponse(context.chart.watchlist(source))
        except ChartError as exc:
            return chart_failure(exc)

    @router.post("/api/chart/watchlist", dependencies=[Depends(guard)])
    def chart_watchlist_add(request: Request, payload: WatchlistSymbol) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        chart_guard()
        assert context.chart is not None
        try:
            result = context.chart.add_watchlist(payload.source, payload.symbol)
        except ChartError as exc:
            return chart_failure(exc)
        # The watchlist only curates charts. Alert opt-in belongs solely to the
        # chart's alert button; adding a chart must not silently create alerts.
        return JSONResponse(result)

    @router.delete("/api/chart/watchlist", dependencies=[Depends(guard)])
    def chart_watchlist_remove(request: Request, payload: WatchlistSymbol) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        chart_guard()
        assert context.chart is not None
        try:
            result = context.chart.remove_watchlist(payload.source, payload.symbol)
        except ChartError as exc:
            return chart_failure(exc)
        # Removing a chart must not undo an explicit alert opt-in either.
        return JSONResponse(result)

    @router.get("/api/chart/alerts")
    def chart_alerts(
        source: Annotated[str, Query(max_length=32)],
        symbol: Annotated[str, Query(max_length=40)],
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> dict[str, object]:
        """Labelled BUY/SELL markers for one chart source and symbol.

        The worker stores rows under the lane that actually served the candles
        (``nse_live`` falls back to ``nse_delayed``), so resolve the requested
        source here too. ``resolved`` lets the chart match rows whose label is
        the serving lane while still showing the user's selected source.
        """
        resolved = context.resolve_alert_source(source)
        store = context.ui_alert_store
        rows = store.chart_alerts(resolved, symbol, limit=limit) if store is not None else []
        return {
            "ok": True,
            "source": source,
            "resolved": resolved,
            "symbol": symbol,
            "alerts": rows,
        }

    @router.get("/api/chart/stream")
    async def chart_stream(
        request: Request,
        source: Annotated[str, Query(max_length=32)] = "kite_live",
        symbol: Annotated[str, Query(max_length=80)] = "",
        interval: Annotated[str, Query(max_length=8)] = "1m",
    ) -> StreamingResponse:
        chart_guard()
        if source != "kite_live":
            raise HTTPException(
                status_code=422,
                detail="Streaming is only supported for the live Kite feed.",
            )
        if context.feed is None:
            raise HTTPException(status_code=503, detail="Live feed service is not available.")
        _ensure_feed_for(source, symbol)

        client = SSEClient(symbol=symbol, interval=interval)
        # Cap check and registration happen under one lock: two tabs opening
        # together can no longer both pass a stale len() check.
        if not context.feed.admit_sse_client(client):
            raise HTTPException(
                status_code=429,
                detail="Too many concurrent stream connections. Try again later.",
            )

        async def event_generator() -> AsyncIterator[str]:
            try:
                st = context.feed.status().as_dict()
                yield f"event: status\ndata: {json.dumps(st)}\n\n"

                last_heartbeat = time.monotonic()
                while not await request.is_disconnected():
                    # client.get() blocks; run it in a worker thread so the
                    # event loop keeps serving every other request (F17).
                    event = await asyncio.to_thread(client.get, 0.5)
                    while event is not None:
                        yield f"event: {event.event}\ndata: {json.dumps(event.data)}\n\n"
                        event = client.get(timeout=0)
                    now = time.monotonic()
                    if now - last_heartbeat >= 15.0:
                        last_heartbeat = now
                        yield ": heartbeat\n\n"
                    await asyncio.sleep(0)
            finally:
                context.feed.unregister_sse_client(client)
                client.close()

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/api/chart/feed-status")
    def chart_feed_status() -> JSONResponse:
        chart_guard()
        if context.feed is None:
            return JSONResponse({"ok": False, "status": None, "is_simulated": False})
        return JSONResponse(
            {
                "ok": True,
                "status": context.feed.status().as_dict(),
                "is_simulated": bool(
                    context.simulate_kite or getattr(context.feed, "is_simulated", False)
                ),
            }
        )

    return router

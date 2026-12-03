"""Alert feed, demo timeline/stream and one-shot test-alert routes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ...core.clock import IST
from ...prediction.profiles import PREDICTION_PROFILES, enabled_prediction_profiles
from ..hosted import write_guard
from ..multi_source_alerts import SOURCE_PROFILES, enabled_sources, notify_sources
from ..multi_source_store import SOURCE_ALERT_RETENTION_DAYS
from ..security import require_csrf_token, require_same_origin
from .shared import _ndjson

if TYPE_CHECKING:
    from ..app import UiContext


def alerts_router(context: UiContext) -> APIRouter:
    """Build the router for alert reads, the demo replay and the test alert."""
    router = APIRouter()
    guard = write_guard(bool(context.hosted))

    @router.get("/api/alerts/diagnostics")
    def diagnostics() -> dict[str, Any]:
        """Read-only answer to "why is nothing showing?" for the UI and owner."""
        status = context.status.snapshot()
        persisted = enabled_sources(settings=context.settings)
        runtime = sorted(context.runtime_alert_sources)
        active = list(dict.fromkeys([*persisted, *runtime]))
        worker = context.source_alert_worker
        worker_active = worker is not None
        worker_snapshot = (
            worker.snapshot()
            if worker is not None
            else {"last_poll_ts": None, "last_candle_ts": {}}
        )
        notify = notify_sources(settings=context.settings)
        configured = (
            getattr(context.settings, "prediction_profiles", "") if context.settings else ""
        )
        profiles = (
            tuple(
                item
                for raw in str(configured).split(",")
                if (item := raw.strip()) in PREDICTION_PROFILES
            )
            if str(configured or "").strip()
            else enabled_prediction_profiles()
        )
        reasons: list[str] = []
        if not status.running:
            reasons.append("The bot process is not running (`kite-alerts run`).")
        # An active worker already polls a source, so claiming none is opted in
        # would be false. Only say it when there genuinely is no lane at all.
        if not active and not worker_active:
            reasons.append("No chart alert source is opted in (ALERT_SOURCES).")
        if not context.ui_alert_store:
            reasons.append("The labelled alert store is unavailable.")
        if profiles and not any(source.endswith("_model") for source in active):
            reasons.append("Prediction profiles are enabled but are not wired to a source yet.")
        return {
            "ok": True,
            "bot_running": bool(status.running),
            "bot_detail": status.detail,
            "sources_active": active,
            "runtime_alert_sources": runtime,
            "data_source": {item: context.resolve_alert_source(item) for item in active},
            "last_candle_ts": worker_snapshot["last_candle_ts"],
            "last_poll_ts": worker_snapshot["last_poll_ts"],
            "notify_sources": list(notify),
            "prediction_profiles": list(profiles),
            "source_worker_active": worker_active,
            "bot_store_available": context.history.path.exists(),
            "ui_store_available": context.ui_alert_store is not None,
            "reasons": reasons,
        }

    @router.get("/api/alerts/sources")
    def alert_sources() -> dict[str, Any]:
        """Which labelled lanes are on, and what the worker last did.

        ``persisted`` is the ``.env`` opt-in, ``runtime`` is the session-only
        addition made from the Chart page, and ``active`` is their union.
        ``resolved`` shows the lane that will actually serve each request after
        fallbacks (for example ``nse_live`` -> ``nse_delayed`` without a token).
        """
        persisted = list(enabled_sources(settings=context.settings))
        runtime = sorted(context.runtime_alert_sources)
        active = list(dict.fromkeys([*persisted, *runtime]))
        worker = context.source_alert_worker
        snapshot = (
            worker.snapshot()
            if worker is not None
            else {"last_poll_ts": None, "last_candle_ts": {}}
        )
        return {
            "persisted": persisted,
            "runtime": runtime,
            "active": active,
            "pairs": context.alert_pairs(),
            "worker_active": worker is not None,
            "last_poll_ts": snapshot["last_poll_ts"],
            "last_candle_ts": snapshot["last_candle_ts"],
            "resolved": {item: context.resolve_alert_source(item) for item in active},
        }

    @router.post("/api/alerts/sources", dependencies=[Depends(guard)])
    def set_alert_source(request: Request, payload: dict[str, Any]) -> JSONResponse:
        """Opt into a labelled alert lane from the Chart page, for this session.

        With only ``source`` this keeps the original whole-source behaviour.
        With ``source`` **and** ``symbol`` it opts into just that combination:
        the worker then evaluates (and the feeds show) only those pairs. The
        chart's "Enable alerts" control uses the per-pair form. Nothing is
        persisted to .env and no external notification channel is involved.
        """
        require_same_origin(request)
        require_csrf_token(request)
        source = str(payload.get("source", "")).strip()
        symbol = str(payload.get("symbol", "")).strip().upper()
        enabled = bool(payload.get("enabled", True))
        if source not in SOURCE_PROFILES or source == "kite_live":
            raise HTTPException(status_code=422, detail="labelled source required")
        if symbol:
            if symbol not in set(context._source_symbols(source)):
                raise HTTPException(status_code=422, detail="unsupported symbol for this source")
            if enabled:
                context.enable_alert_pair(source, symbol)
            else:
                context.disable_alert_pair(source, symbol)
        else:
            if enabled:
                context.runtime_alert_sources.add(source)
            else:
                context.runtime_alert_sources.discard(source)
        context._configure_source_worker(start=True)
        return JSONResponse(
            {
                "ok": True,
                "source": source,
                "symbol": symbol,
                "enabled": enabled,
                "active": sorted(context.runtime_alert_sources),
                "pairs": context.alert_pairs(),
            }
        )

    @router.get("/api/alerts/recent")
    def recent(
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        return context.history.recent(limit=limit)

    @router.get("/api/alerts/history")
    def history(
        symbol: Annotated[str | None, Query(max_length=40)] = None,
        side: Annotated[str | None, Query(max_length=8)] = None,
        source: Annotated[str | None, Query(max_length=32)] = None,
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        """Unified, labelled history: bot alerts + opt-in source alerts.

        Every row carries ``source``, ``badge`` and ``market`` so a delayed or
        crypto alert can never be mistaken for a Kite live alert. Only the
        current and previous IST day of history are exposed; older rows are
        deleted by the source-alert worker.
        """
        if side and str(side).upper() not in {"BUY", "SELL"}:
            raise HTTPException(status_code=422, detail="side must be BUY or SELL")
        if source not in (None, *SOURCE_PROFILES):
            raise HTTPException(status_code=422, detail="unknown alert source")
        try:
            page_result = context.history.read_page(page=1, page_size=100)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        items: list[dict[str, Any]] = []
        if source in (None, "kite_live"):
            for row in page_result.items:
                enriched = dict(row)
                enriched.update(
                    {
                        "source": "kite_live",
                        "badge": "LIVE",
                        "market": "NSE / Kite Connect",
                        "day": str(row.get("ts", ""))[:10],
                    }
                )
                items.append(enriched)
        store = context.ui_alert_store
        if store is not None and source != "kite_live":
            items.extend(store.recent(limit=200, source=source))
        # Enforce the retention window (current + previous IST day) on BOTH lanes,
        # not just the UI store (the bot store retains 365 days for the CLI).
        cutoff = str(
            (pd.Timestamp.now(tz=IST) - pd.Timedelta(days=SOURCE_ALERT_RETENTION_DAYS)).date()
        )
        filtered_items = [
            row
            for row in items
            if str(row.get("ts", ""))[:10] >= cutoff
            and (not symbol or str(row.get("symbol", "")).upper() == symbol.upper())
            and (not side or str(row.get("side", "")).upper() == side.upper())
            and (
                str(row.get("source", "")) == "kite_live"
                or context.in_alert_scope(str(row.get("source", "")), str(row.get("symbol", "")))
            )
        ]
        all_symbols = sorted({str(row.get("symbol", "")) for row in items if row.get("symbol")})
        items = filtered_items
        items.sort(key=lambda row: str(row.get("ts", "")), reverse=True)
        total = len(items)
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": max(1, (total + page_size - 1) // page_size),
            "message": (
                None if items else (page_result.message or "No alerts in the last two days.")
            ),
            "symbols": all_symbols,
            "available": page_result.available,
        }

    @router.get("/api/ui-alerts")
    def ui_alerts(
        source: Annotated[str | None, Query(max_length=32)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """Labelled informational alerts (delayed/crypto), newest first."""
        store = context.ui_alert_store
        rows = store.recent(limit=limit, source=source) if store is not None else []
        rows = [
            row
            for row in rows
            if context.in_alert_scope(str(row.get("source", "")), str(row.get("symbol", "")))
        ]
        return {
            "items": rows,
            "available": store is not None,
            "sources": [
                {"id": key, "label": p.label, "badge": p.badge, "market": p.market}
                for key, p in SOURCE_PROFILES.items()
                if key != "kite_live"
            ],
        }

    @router.get("/api/ui-alerts/today")
    def today_context(
        source: Annotated[str | None, Query(max_length=32)] = None,
        symbol: Annotated[str | None, Query(max_length=40)] = None,
        side: Annotated[str | None, Query(max_length=8)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 10,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """Today's labelled market signals only, newest first.

        This is dashboard Area 2. Bot alerts stay on ``/api/alerts/history``;
        the two lists are deliberately never merged here, so a delayed, forex
        or crypto signal can never be shown as a bot alert.
        """
        market_sources = tuple(key for key in SOURCE_PROFILES if key != "kite_live")
        if source not in (None, *market_sources):
            raise HTTPException(status_code=422, detail="unknown market signal source")
        if side and str(side).upper() not in {"BUY", "SELL"}:
            raise HTTPException(status_code=422, detail="side must be BUY or SELL")
        day = pd.Timestamp.now(tz=IST).strftime("%Y-%m-%d")
        store = context.ui_alert_store
        # Push source/symbol into the DB query so the LIMIT applies *after* filtering,
        # not before (defect: oldest alerts for a source+symbol were silently dropped).
        rows: list[dict[str, Any]] = (
            store.recent(limit=200, day=day, source=source, symbol=symbol) if store else []
        )
        symbols = sorted({str(row.get("symbol", "")) for row in rows if row.get("symbol")})
        wanted_side = str(side).upper() if side else None
        filtered = [
            row
            for row in rows
            if (not wanted_side or str(row.get("side", "")).upper() == wanted_side)
            and context.in_market_signals_scope(
                str(row.get("source", "")), str(row.get("symbol", ""))
            )
        ]
        items = filtered[offset : offset + limit]
        active = {
            item
            for item in (
                *enabled_sources(settings=context.settings),
                *context.runtime_alert_sources,
            )
            if item in SOURCE_PROFILES and item != "kite_live"
        }
        return {
            "day": day,
            "items": items,
            "latest": filtered[0] if filtered else None,
            "symbols": symbols,
            "sources": [
                {
                    "id": key,
                    "label": profile.label,
                    "badge": profile.badge,
                    "market": profile.market,
                    "active": key in active,
                }
                for key, profile in SOURCE_PROFILES.items()
                if key != "kite_live"
            ],
            "active_sources": sorted(active),
            "worker_active": context.source_alert_worker is not None,
            "message": None if items else "No market signals yet today.",
            "total": len(filtered),
            "limit": limit,
            "offset": offset,
        }

    @router.get("/api/dashboard/hero")
    def dashboard_hero() -> dict[str, Any]:
        """Hero dashboard data: alert tokens, sector radar, watchlist picks, EOD projection."""
        store = context.ui_alert_store
        rows: list[dict[str, Any]] = store.recent(limit=50) if store is not None else []

        # Alert tokens - newest first, limited to 5
        alert_tokens = []
        for row in rows[:5]:
            alert_tokens.append(
                {
                    "source": str(row.get("source", "")),
                    "symbol": str(row.get("symbol", "")),
                    "side": str(row.get("side", "")),
                    "price": float(row.get("price", 0) or 0),
                    "ts": str(row.get("ts", ""))[:16],
                    "badge": str(row.get("badge", "")),
                }
            )

        # Sector radar - aggregate by source/market
        sector_map: dict[str, int] = {}
        for row in rows:
            source = str(row.get("source", ""))
            market = str(row.get("market", ""))
            key = source if source else market
            if key:
                sector_map[key] = sector_map.get(key, 0) + 1
        sectors = [
            {"name": name, "score": score}
            for name, score in sorted(sector_map.items(), key=lambda x: -x[1])[:3]
        ]

        # Watchlist picks - top symbols by alert count
        symbol_map: dict[str, int] = {}
        for row in rows:
            sym = str(row.get("symbol", ""))
            if sym:
                symbol_map[sym] = symbol_map.get(sym, 0) + 1
        picks = [
            {"symbol": sym, "score": score}
            for sym, score in sorted(symbol_map.items(), key=lambda x: -x[1])[:3]
        ]

        # EOD projection - ATR-scaled ranges (placeholder using price ± ATR estimate)
        projections = []
        for row in rows[:3]:
            sym = str(row.get("symbol", ""))
            price = float(row.get("price", 0) or 0)
            if price > 0:
                atr_multiple = price * 0.02  # 2% ATR estimate
                projections.append(
                    {
                        "symbol": sym,
                        "range": f"{price - atr_multiple:.0f} to {price + atr_multiple:.0f}",
                    }
                )

        return {
            "alert_tokens": alert_tokens,
            "sectors": sectors,
            "picks": picks,
            "projections": projections,
        }

    @router.delete("/api/ui-alerts/market-signals", dependencies=[Depends(guard)])
    def clear_market_signals(
        request: Request,
        source: Annotated[str | None, Query(max_length=32)] = None,
        symbol: Annotated[str | None, Query(max_length=40)] = None,
        side: Annotated[str | None, Query(max_length=8)] = None,
    ) -> JSONResponse:
        """Clear market signals from the UI store, filtered by current view.

        If source/symbol/side are provided, only matching alerts are cleared.
        If all are omitted, all market signals are cleared.
        This does NOT affect the bot's actual alert history (kite_live).
        """
        require_same_origin(request)
        require_csrf_token(request)
        if side and str(side).upper() not in {"BUY", "SELL"}:
            raise HTTPException(status_code=422, detail="side must be BUY or SELL")
        store = context.ui_alert_store
        cleared = 0
        if store is not None:
            cleared = store.clear(source=source, symbol=symbol, side=side.upper() if side else None)
        return JSONResponse({"ok": True, "cleared": True, "count": cleared})

    @router.get("/api/demo/timeline")
    def demo_timeline() -> dict[str, Any]:
        return context.demo().payload()

    @router.get("/api/demo/stream")
    def demo_stream() -> StreamingResponse:
        timeline = context.demo()
        return StreamingResponse(
            _ndjson(timeline),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/test-alert", dependencies=[Depends(guard)])
    def test_alert(request: Request) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        outcome = context.test_alerts.send()
        payload = outcome.as_dict()
        if outcome.retry_after > 0:
            return JSONResponse(
                payload,
                status_code=429,
                headers={"Retry-After": str(max(1, math.ceil(outcome.retry_after)))},
            )
        if context.settings is None:
            return JSONResponse(payload, status_code=503)
        return JSONResponse(payload)

    return router

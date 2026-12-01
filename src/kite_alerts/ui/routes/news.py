"""Read-only news feed and live keyword editor (no trading actions)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from ..hosted import write_guard
from ..security import require_csrf_token, require_same_origin
from .shared import _error

if TYPE_CHECKING:
    from ..app import UiContext


def news_router(context: UiContext) -> APIRouter:
    router = APIRouter()
    guard = write_guard(bool(context.hosted))

    @router.get("/api/news")
    async def news(
        region: Annotated[str | None, Query(max_length=16)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 10,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        store = context.news_store
        worker = context.news_worker
        # A serverless instance has its own ephemeral store and loses the
        # lifespan task when the response ends. Let the reading request do one
        # throttled fetch so a cold instance can show headlines; an instance
        # that already has rows never re-polls here.
        if store is not None and worker is not None:
            await worker.refresh_if_empty()
        items = store.recent(region=region, limit=limit, offset=offset) if store is not None else []
        total = store.count(region=region) if store is not None else 0
        return {
            "ok": True,
            "items": items,
            "available": store is not None,
            "worker": context.news_worker is not None,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @router.get("/api/news/refresh")
    async def refresh_news() -> dict[str, Any]:
        """Fetch the configured RSS feeds once, on demand.

        The background worker already polls every 30 s; this lets the owner
        force a refresh without waiting. It is deliberately read-only from the
        operator's point of view: it fetches public feeds, dedups by GUID and
        returns how many new headlines landed.
        """
        store = context.news_store
        worker = context.news_worker
        if store is None or worker is None:
            return {"ok": False, "stored": 0, "total": 0, "available": False}
        stored = await worker.step()
        return {
            "ok": True,
            "stored": stored,
            "total": store.count(),
            "available": True,
        }

    @router.get("/api/news/status")
    def news_status() -> dict[str, Any]:
        return {
            "ok": True,
            "enabled": context.news_worker is not None,
            "feeds": len(context.news_worker.feeds) if context.news_worker else 0,
        }

    @router.get("/api/news/keywords")
    def keywords() -> dict[str, Any]:
        store = context.news_store
        return {"ok": True, "items": store.keywords() if store is not None else []}

    @router.post("/api/news/keywords", dependencies=[Depends(guard)])
    def add_keyword(request: Request, payload: dict[str, Any]) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        if context.news_store is None:
            return _error(
                503, "The news store is unavailable on this deployment.", "storage_unavailable"
            )
        keyword = str(payload.get("keyword", "")).strip()
        if not keyword:
            raise HTTPException(status_code=422, detail="keyword is required")
        row = context.news_store.add_keyword(keyword, str(payload.get("ticker", "")))
        return JSONResponse({"ok": True, "item": row})

    @router.put("/api/news/keywords/{keyword_id}", dependencies=[Depends(guard)])
    def update_keyword(keyword_id: int, request: Request, payload: dict[str, Any]) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        if context.news_store is None:
            return _error(
                503, "The news store is unavailable on this deployment.", "storage_unavailable"
            )
        row = context.news_store.update_keyword(
            keyword_id,
            keyword=payload.get("keyword"),
            ticker=payload.get("ticker"),
            enabled=payload.get("enabled"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="keyword not found")
        return JSONResponse({"ok": True, "item": row})

    @router.delete("/api/news/keywords/{keyword_id}", dependencies=[Depends(guard)])
    def delete_keyword(keyword_id: int, request: Request) -> JSONResponse:
        require_same_origin(request)
        require_csrf_token(request)
        if context.news_store is None:
            return _error(
                503, "The news store is unavailable on this deployment.", "storage_unavailable"
            )
        if not context.news_store.delete_keyword(keyword_id):
            raise HTTPException(status_code=404, detail="keyword not found")
        return JSONResponse({"ok": True})

    return router

"""GET /api/health — liveness plus market-source and LLM status."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.context import AppContext, get_ctx
from app.llm import llm_status


def create_health_router() -> APIRouter:
    router = APIRouter(prefix="/api", tags=["system"])

    @router.get("/health")
    def health(ctx: AppContext = Depends(get_ctx)) -> dict:
        return {
            "status": "ok",
            "market": ctx.market_source.status(),
            "llm": llm_status(),
        }

    return router

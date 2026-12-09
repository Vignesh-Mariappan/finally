"""Portfolio routes: valuation, trading, and value history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.context import AppContext, get_ctx
from app.services import portfolio as svc


class TradeRequest(BaseModel):
    ticker: str
    quantity: float
    side: str


def create_portfolio_router() -> APIRouter:
    router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])

    @router.get("")
    def get_portfolio(ctx: AppContext = Depends(get_ctx)) -> dict:
        return svc.get_portfolio(ctx)

    @router.post("/trade")
    async def trade(body: TradeRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
        return await svc.execute_trade(ctx, body.ticker, body.side, body.quantity)

    @router.get("/history")
    def history(
        limit: int = Query(1000, ge=1, le=5000),
        ctx: AppContext = Depends(get_ctx),
    ) -> dict:
        return {"snapshots": svc.get_portfolio_history(ctx, limit)}

    return router

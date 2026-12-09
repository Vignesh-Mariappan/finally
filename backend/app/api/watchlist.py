"""Watchlist routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from app.context import AppContext, get_ctx
from app.services import portfolio as svc


class AddTickerRequest(BaseModel):
    ticker: str


def create_watchlist_router() -> APIRouter:
    router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])

    @router.get("")
    def list_watchlist(ctx: AppContext = Depends(get_ctx)) -> dict:
        return {"tickers": svc.get_watchlist(ctx)}

    @router.post("", status_code=201)
    async def add(body: AddTickerRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
        return await svc.add_ticker(ctx, body.ticker)

    @router.delete("/{ticker}", status_code=204)
    async def remove(ticker: str, ctx: AppContext = Depends(get_ctx)) -> Response:
        await svc.remove_ticker(ctx, ticker)
        return Response(status_code=204)

    return router

"""FastAPI router for ``POST /api/chat`` and ``GET /api/chat/history``."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app import db
from app.context import AppContext
from app.context import get_ctx as default_get_ctx

from .chat import handle_chat
from .client import LLMNotConfiguredError


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value


def create_chat_router(get_ctx: Callable[..., AppContext] = default_get_ctx) -> APIRouter:
    """Fresh router with prefix ``/api/chat``. ``get_ctx`` is the AppContext dependency."""
    router = APIRouter(prefix="/api/chat", tags=["chat"])

    @router.post("")
    async def post_chat(
        body: ChatRequest, request: Request, ctx: AppContext = Depends(get_ctx)
    ) -> dict:
        settings = getattr(request.app.state, "settings", None)
        try:
            return await handle_chat(ctx, body.message, settings)
        except LLMNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from None

    @router.get("/history")
    def chat_history(
        limit: int = Query(50, ge=1, le=500), ctx: AppContext = Depends(get_ctx)
    ) -> dict:
        rows = db.list_chat_messages(ctx.db_path, ctx.user_id, limit=limit)
        return {
            "messages": [
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "actions": r["actions"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        }

    return router

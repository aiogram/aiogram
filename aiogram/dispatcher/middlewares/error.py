from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from aiogram.dispatcher.event.bases import UNHANDLED, SkipHandler
from aiogram.types import TelegramObject, Update
from aiogram.types.error_event import ErrorEvent

from .base import BaseMiddleware, MiddlewareContext

if TYPE_CHECKING:
    from aiogram.dispatcher.router import Router


class ErrorsMiddleware(BaseMiddleware[TelegramObject, dict[str, Any]]):
    def __init__(self, router: Router):
        self.router = router

    async def __call__(self, ctx: MiddlewareContext[TelegramObject, dict[str, Any]]) -> Any:
        try:
            return await ctx.next()
        except SkipHandler:  # pragma: no cover
            raise
        except Exception as e:
            response = await self.router.propagate_event(
                update_type="error",
                event=ErrorEvent(update=cast(Update, ctx.event), exception=e),
                **ctx.data,
            )
            if response is not UNHANDLED:
                return response
            raise

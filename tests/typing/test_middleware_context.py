# E-06 (D41): BaseMiddleware and MiddlewareContext are generic over the event and the data.
from typing import Any, assert_type

from aiogram import BaseMiddleware, Bot, Dispatcher, Router
from aiogram.dispatcher.event.handler import HandlerObject
from aiogram.dispatcher.middlewares.base import MiddlewareContext
from aiogram.dispatcher.middlewares.data import MiddlewareData, OuterData
from aiogram.fsm.middleware import FSMContextMiddleware
from aiogram.types import Message, TelegramObject, Update


class AppData(MiddlewareData):
    db: str


class Throttle(BaseMiddleware[Message, AppData]):
    async def __call__(self, ctx: MiddlewareContext[Message, AppData]) -> Any:
        assert_type(ctx.event, Message)
        assert_type(ctx.data["db"], str)
        assert_type(ctx.data["handler"], HandlerObject)
        assert_type(ctx.data["bot"], Bot)
        ctx.data["nope"]  # type: ignore[typeddict-item]
        return await ctx.next()


class Plain(BaseMiddleware):
    async def __call__(self, ctx: MiddlewareContext) -> Any:
        assert_type(ctx.event, TelegramObject)
        assert_type(ctx.data, dict[str, Any])
        return await ctx.next()


async def ban_check(ctx: MiddlewareContext[Update, OuterData]) -> Any:
    assert_type(ctx.data["event_context"].user_id, int | None)
    ctx.data["event_update"]  # type: ignore[typeddict-item]
    return await ctx.next()


dp = Dispatcher()
router = Router()
registered = dp.update.outer_middleware(ban_check, before=FSMContextMiddleware)
assert registered is ban_check
assert_type(router.message.middleware(Throttle()), Throttle)
router.message.middleware(after=Throttle)(Plain())


@router.message(middlewares=[Throttle(), Plain()])
async def handler(message: Message) -> None: ...

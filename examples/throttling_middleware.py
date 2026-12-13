import asyncio
import logging
import sys
import time
from collections.abc import Awaitable, Callable
from os import getenv
from typing import Any

from aiogram import BaseMiddleware, Bot, Dispatcher, Router, flags
from aiogram.dispatcher.flags import get_flag
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, TelegramObject

# Bot token can be obtained via https://t.me/BotFather
TOKEN = getenv("BOT_TOKEN")

router = Router(name=__name__)


class ThrottlingMiddleware(BaseMiddleware):
    """
    Lets every user trigger handlers at most once per ``rate`` seconds.

    Handlers share one limit by default. A handler can get its own limit with the
    ``rate_limit`` flag: ``@flags.rate_limit(rate=30, key="report")``.

    The timestamps are kept in memory, so the limit works within one bot process.
    If the bot runs in several processes, keep them in a shared storage (e.g. Redis) instead.
    """

    def __init__(self, rate: float = 1.0, cleanup_interval: float = 60.0) -> None:
        self.rate = rate
        self.cleanup_interval = cleanup_interval
        # (key, user id) -> moment (time.monotonic()) when the user is allowed again
        self._allowed_at: dict[tuple[str, int], float] = {}
        self._next_cleanup = 0.0

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:  # e.g. channel posts have no sender
            return await handler(event, data)

        # Flags of the matched handler are known only in inner middlewares (after filters)
        limit = get_flag(data, "rate_limit", default={})
        rate = limit.get("rate", self.rate)
        key = (limit.get("key", "default"), user.id)

        now = time.monotonic()
        self._forget_expired(now)
        if self._allowed_at.get(key, 0.0) > now:
            # Too often: drop the update without calling the handler.
            # If you want to warn the user here, do it at most once per period,
            # otherwise the bot itself starts flooding the chat.
            return None

        self._allowed_at[key] = now + rate
        return await handler(event, data)

    def _forget_expired(self, now: float) -> None:
        # Without this the dictionary would keep an entry for every user forever
        if now < self._next_cleanup:
            return
        self._next_cleanup = now + self.cleanup_interval
        self._allowed_at = {
            key: moment for key, moment in self._allowed_at.items() if moment > now
        }


@router.message(CommandStart())
async def command_start_handler(message: Message) -> None:
    await message.answer("Hello! Send me something, but not more often than once a second.")


@router.message(Command("report"))
@flags.rate_limit(rate=30, key="report")
async def command_report_handler(message: Message) -> None:
    """
    This handler has its own limit: one report per 30 seconds
    """
    await message.answer("Thanks, the report is sent! The next one can be sent in 30 seconds.")


@router.message()
async def echo_handler(message: Message) -> None:
    try:
        await message.send_copy(chat_id=message.chat.id)
    except TypeError:
        await message.answer("Nice try!")


async def main() -> None:
    bot = Bot(token=TOKEN)

    dp = Dispatcher()
    # Inner middleware: it runs only when an update matched a handler,
    # so messages that no handler would process are not counted.
    # Registered on the dispatcher, it also applies to all included routers.
    throttling = ThrottlingMiddleware(rate=1.0)
    dp.message.middleware(throttling)
    # The same instance can limit button presses too (they will share the limit):
    # dp.callback_query.middleware(throttling)
    dp.include_router(router)

    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    asyncio.run(main())

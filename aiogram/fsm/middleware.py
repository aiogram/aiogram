from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast

from aiogram import Bot
from aiogram.dispatcher.middlewares.base import BaseMiddleware, MiddlewareContext
from aiogram.dispatcher.middlewares.user_context import EVENT_CONTEXT_KEY, EventContext
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import (
    DEFAULT_DESTINY,
    BaseEventIsolation,
    BaseStorage,
    IsolationScope,
    StorageKey,
)
from aiogram.fsm.strategy import FSMStrategy, apply_strategy
from aiogram.types import TelegramObject

if TYPE_CHECKING:
    from aiogram.fsm.data import DataAdapter


class FSMContextMiddleware(BaseMiddleware[TelegramObject, dict[str, Any]]):
    def __init__(
        self,
        storage: BaseStorage,
        events_isolation: BaseEventIsolation,
        strategy: FSMStrategy = FSMStrategy.USER_IN_CHAT,
        key_on_sender_chat: bool = False,
        data_adapters: Sequence["DataAdapter"] = (),
    ) -> None:
        """
        :param storage: FSM storage
        :param events_isolation: events isolation
        :param strategy: FSM strategy
        :param key_on_sender_chat: for messages sent on behalf of a chat
            (anonymous group administrators, users posting as a channel)
            use :code:`sender_chat.id` instead of the placeholder sender user id
            as the user id of the FSM key
        :param data_adapters: typed-data adapters every created :class:`FSMContext` tries
            before the built-in ones
        """
        self.storage = storage
        self.strategy = strategy
        self.events_isolation = events_isolation
        self.key_on_sender_chat = key_on_sender_chat
        self.data_adapters = tuple(data_adapters)
        self._bot_id: tuple[Bot, int] | None = None

    async def __call__(self, ctx: MiddlewareContext[TelegramObject, dict[str, Any]]) -> Any:
        data = ctx.data
        bot: Bot = cast(Bot, data["bot"])
        context = self.resolve_event_context(bot, data)
        data["fsm_storage"] = self.storage
        if context:
            # Bugfix: https://github.com/aiogram/aiogram/issues/1317
            # State should be loaded after lock is acquired
            async with self.events_isolation.lock(key=context.key) as handle:
                scope = context.scope = IsolationScope(self.events_isolation, handle)
                data["isolation_scope"] = scope
                data.update({"state": context, "raw_state": await context.get_state()})
                try:
                    return await ctx.next()
                finally:
                    # PD-04: release hooks run inside the lock (E-11's close_point moves here)
                    if scope._hooks:
                        await scope.run_release_hooks()
        scope = data["isolation_scope"] = IsolationScope()
        try:
            return await ctx.next()
        finally:
            if scope._hooks:
                await scope.run_release_hooks()

    def resolve_event_context(
        self,
        bot: Bot,
        data: dict[str, Any],
        destiny: str = DEFAULT_DESTINY,
    ) -> FSMContext | None:
        event_context: EventContext = cast(EventContext, data.get(EVENT_CONTEXT_KEY))
        return self.resolve_context(
            bot=bot,
            chat_id=event_context.chat_id,
            user_id=self._event_user_id(event_context),
            thread_id=event_context.thread_id,
            business_connection_id=event_context.business_connection_id,
            destiny=destiny,
            is_guest=event_context.is_guest,
        )

    def resolve_key(
        self,
        bot_id: int,
        event_context: EventContext,
        destiny: str = DEFAULT_DESTINY,
    ) -> StorageKey | None:
        """
        Resolve the FSM storage key of an event: the isolation key, also used to shard
        one bot's updates across threads. It equals the key of
        :meth:`resolve_event_context` for the same event.

        Pure: no I/O, no :code:`await`, no storage or isolation access.

        :param bot_id: bot id
        :param event_context: event context built by :code:`UserContextMiddleware`
        :param destiny: storage key destiny
        :return: the key, or :code:`None` when the event has no chat and no user
        """
        ids = self._apply_strategy(
            event_context.chat_id, self._event_user_id(event_context), event_context.thread_id
        )
        if ids is None:
            return None
        chat_id, user_id, thread_id = ids
        return StorageKey(
            user_id=user_id,
            chat_id=chat_id,
            bot_id=bot_id,
            thread_id=thread_id,
            business_connection_id=event_context.business_connection_id,
            destiny=destiny,
            is_guest=event_context.is_guest,
        )

    def resolve_context(
        self,
        bot: Bot,
        chat_id: int | None,
        user_id: int | None,
        thread_id: int | None = None,
        business_connection_id: str | None = None,
        destiny: str = DEFAULT_DESTINY,
        is_guest: bool = False,
    ) -> FSMContext | None:
        ids = self._apply_strategy(chat_id, user_id, thread_id)
        if ids is None:
            return None
        chat_id, user_id, thread_id = ids
        return self.get_context(
            bot=bot,
            chat_id=chat_id,
            user_id=user_id,
            thread_id=thread_id,
            business_connection_id=business_connection_id,
            destiny=destiny,
            is_guest=is_guest,
        )

    def _event_user_id(self, event_context: EventContext) -> int | None:
        if (
            self.key_on_sender_chat
            and event_context.sender_chat is not None
            and event_context.chat is not None
            and event_context.chat.type != ChatType.CHANNEL
        ):
            return event_context.sender_chat.id
        return event_context.user_id

    def _apply_strategy(
        self, chat_id: int | None, user_id: int | None, thread_id: int | None
    ) -> tuple[int, int, int | None] | None:
        if chat_id is None:
            chat_id = user_id
        elif user_id is None and self.strategy in {FSMStrategy.CHAT, FSMStrategy.CHAT_TOPIC}:
            # CHAT/CHAT_TOPIC are chat-scoped, so missing user_id can fallback to chat_id.
            user_id = chat_id

        if chat_id is None or user_id is None:
            return None
        return apply_strategy(
            chat_id=chat_id,
            user_id=user_id,
            thread_id=thread_id,
            strategy=self.strategy,
        )

    def _get_bot_id(self, bot: Bot) -> int:
        # ponytail: one entry, swapped as one tuple (atomic without the GIL); a multi-bot
        # dispatcher alternates and falls back to bot.id. Remove once Bot computes its id at
        # init (D-01).
        cached = self._bot_id
        if cached is not None and cached[0] is bot:
            return cached[1]
        bot_id = bot.id
        self._bot_id = (bot, bot_id)
        return bot_id

    def get_context(
        self,
        bot: Bot,
        chat_id: int,
        user_id: int,
        thread_id: int | None = None,
        business_connection_id: str | None = None,
        destiny: str = DEFAULT_DESTINY,
        is_guest: bool = False,
    ) -> FSMContext:
        return FSMContext(
            storage=self.storage,
            key=StorageKey(
                user_id=user_id,
                chat_id=chat_id,
                bot_id=self._get_bot_id(bot),
                thread_id=thread_id,
                business_connection_id=business_connection_id,
                destiny=destiny,
                is_guest=is_guest,
            ),
            adapters=self.data_adapters,
        )

    async def close(self) -> None:
        await self.storage.close()
        await self.events_isolation.close()

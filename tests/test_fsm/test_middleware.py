import asyncio
import logging
from datetime import datetime

import pytest

from aiogram import Dispatcher
from aiogram.dispatcher.middlewares.user_context import EVENT_CONTEXT_KEY, EventContext
from aiogram.fsm.context import FSMContext
from aiogram.fsm.middleware import FSMContextMiddleware
from aiogram.fsm.storage.base import IsolationScope
from aiogram.fsm.storage.memory import DisabledEventIsolation, MemoryStorage
from aiogram.fsm.strategy import FSMStrategy
from aiogram.types import Chat, Message, Poll, PollOption, Update, User
from tests.mocked_bot import MockedBot
from tests.test_fsm.storage.test_isolation import turns

CHANNEL_ID = -1001234567890
THREAD_ID = 42
GROUP_ID = -1001
CHANNEL_BOT = User(id=136817688, is_bot=True, first_name="Channel", username="Channel_Bot")


def create_middleware(
    strategy: FSMStrategy, key_on_sender_chat: bool = False
) -> FSMContextMiddleware:
    return FSMContextMiddleware(
        storage=MemoryStorage(),
        events_isolation=DisabledEventIsolation(),
        strategy=strategy,
        key_on_sender_chat=key_on_sender_chat,
    )


class TestFSMContextMiddleware:
    def test_resolve_context_for_channel_in_chat_strategy(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.CHAT)

        context = middleware.resolve_context(
            bot=bot,
            chat_id=CHANNEL_ID,
            user_id=None,
        )

        assert context is not None
        assert context.key.chat_id == CHANNEL_ID
        assert context.key.user_id == CHANNEL_ID

    def test_resolve_context_with_missing_user_in_chat_topic_strategy_uses_chat_id_for_user_id(
        self,
    ):
        """
        When user_id is absent (e.g., channel-like updates), chat-scoped strategies
        should still build a stable FSM key by mirroring chat_id into user_id.
        """
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.CHAT_TOPIC)

        context = middleware.resolve_context(
            bot=bot,
            chat_id=CHANNEL_ID,
            user_id=None,
            thread_id=THREAD_ID,
        )

        assert context is not None
        assert context.key.chat_id == CHANNEL_ID
        assert context.key.user_id == CHANNEL_ID
        assert context.key.thread_id == THREAD_ID

    def test_resolve_context_for_channel_in_user_in_chat_strategy(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.USER_IN_CHAT)

        context = middleware.resolve_context(
            bot=bot,
            chat_id=CHANNEL_ID,
            user_id=None,
        )

        assert context is None

    def test_resolve_context_for_channel_in_global_user_strategy(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.GLOBAL_USER)

        context = middleware.resolve_context(
            bot=bot,
            chat_id=CHANNEL_ID,
            user_id=None,
        )

        assert context is None

    def test_resolve_context_for_channel_in_user_in_topic_strategy(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.USER_IN_TOPIC)

        context = middleware.resolve_context(
            bot=bot,
            chat_id=CHANNEL_ID,
            user_id=None,
            thread_id=THREAD_ID,
        )

        assert context is None

    def test_resolve_event_context_passes_is_guest(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.CHAT)
        chat = Chat(id=200, type="private")
        user = User(id=100, is_bot=False, first_name="Test")

        guest = middleware.resolve_event_context(
            bot, {EVENT_CONTEXT_KEY: EventContext(chat=chat, user=user, is_guest=True)}
        )
        own = middleware.resolve_event_context(
            bot, {EVENT_CONTEXT_KEY: EventContext(chat=chat, user=user)}
        )

        assert guest is not None
        assert own is not None
        assert guest.key.is_guest is True
        assert own.key.is_guest is False
        assert guest.key != own.key

    def test_get_context_is_guest_keyword(self):
        bot = MockedBot()
        middleware = create_middleware(FSMStrategy.USER_IN_CHAT)

        assert middleware.get_context(bot, 1, 2).key.is_guest is False
        assert middleware.get_context(bot, 1, 2, is_guest=True).key.is_guest is True

    @pytest.mark.parametrize(
        "key_on_sender_chat,chat,sender_chat,expected_user_id",
        [
            # Disabled by default: the placeholder sender user is used
            [
                False,
                Chat(id=GROUP_ID, type="supergroup"),
                Chat(id=-2001, type="channel"),
                CHANNEL_BOT.id,
            ],
            [
                True,
                Chat(id=GROUP_ID, type="supergroup"),
                Chat(id=-2001, type="channel"),
                -2001,
            ],
            # Anonymous group administrator
            [
                True,
                Chat(id=GROUP_ID, type="supergroup"),
                Chat(id=GROUP_ID, type="supergroup"),
                GROUP_ID,
            ],
            # No sender chat
            [True, Chat(id=GROUP_ID, type="supergroup"), None, CHANNEL_BOT.id],
            # Channels are not affected
            [True, Chat(id=CHANNEL_ID, type="channel"), Chat(id=-2001, type="channel"), None],
        ],
    )
    def test_key_on_sender_chat(
        self,
        key_on_sender_chat: bool,
        chat: Chat,
        sender_chat: Chat | None,
        expected_user_id: int | None,
    ):
        bot = MockedBot()
        middleware = create_middleware(
            FSMStrategy.USER_IN_CHAT, key_on_sender_chat=key_on_sender_chat
        )
        user = None if chat.type == "channel" else CHANNEL_BOT
        event_context = EventContext(chat=chat, user=user, sender_chat=sender_chat)

        context = middleware.resolve_event_context(bot, {EVENT_CONTEXT_KEY: event_context})

        if expected_user_id is None:
            assert context is None
        else:
            assert context is not None
            assert context.key.chat_id == chat.id
            assert context.key.user_id == expected_user_id

    @pytest.mark.parametrize("fsm_key_on_sender_chat", [False, True])
    async def test_dispatcher_fsm_key_on_sender_chat(
        self, bot: MockedBot, fsm_key_on_sender_chat: bool
    ):
        dispatcher = Dispatcher(fsm_key_on_sender_chat=fsm_key_on_sender_chat)
        assert dispatcher.fsm.key_on_sender_chat is fsm_key_on_sender_chat
        assert "fsm_key_on_sender_chat" not in dispatcher.workflow_data
        keys = []

        @dispatcher.message()
        async def handler(message: Message, state):
            keys.append(state.key)

        for update_id, sender_chat_id in enumerate([-2001, -2002], start=1):
            update = Update(
                update_id=update_id,
                message=Message(
                    message_id=update_id,
                    date=datetime.now(),
                    chat=Chat(id=GROUP_ID, type="supergroup"),
                    from_user=CHANNEL_BOT,
                    sender_chat=Chat(id=sender_chat_id, type="channel"),
                    text="test",
                ),
            )
            await dispatcher.feed_update(bot, update)

        if fsm_key_on_sender_chat:
            assert [key.user_id for key in keys] == [-2001, -2002]
        else:
            assert [key.user_id for key in keys] == [CHANNEL_BOT.id, CHANNEL_BOT.id]


class FailingResource:
    """Any attribute access fails: resolve_key must not touch storage or isolation."""

    def __getattr__(self, name):
        msg = f"unexpected access to {name!r}"
        raise AssertionError(msg)


SUPERGROUP = Chat(id=GROUP_ID, type="supergroup")
USER = User(id=100, is_bot=False, first_name="Test")
EVENT_CONTEXTS = [
    EventContext(),
    EventContext(user=USER),
    EventContext(chat=SUPERGROUP),
    EventContext(chat=SUPERGROUP, user=USER),
    EventContext(chat=SUPERGROUP, user=USER, thread_id=THREAD_ID),
    EventContext(chat=SUPERGROUP, user=USER, business_connection_id="bc", is_guest=True),
    EventContext(chat=SUPERGROUP, user=CHANNEL_BOT, sender_chat=Chat(id=-2001, type="channel")),
    EventContext(chat=Chat(id=CHANNEL_ID, type="channel"), sender_chat=SUPERGROUP),
]


class TestResolveKey:
    @pytest.mark.parametrize("strategy", list(FSMStrategy))
    @pytest.mark.parametrize("key_on_sender_chat", [False, True])
    @pytest.mark.parametrize("event_context", EVENT_CONTEXTS)
    @pytest.mark.parametrize("destiny", ["default", "scene"])
    def test_equals_resolve_event_context(
        self, strategy, key_on_sender_chat, event_context, destiny
    ):
        bot = MockedBot()
        middleware = create_middleware(strategy, key_on_sender_chat=key_on_sender_chat)
        context = middleware.resolve_event_context(
            bot, {EVENT_CONTEXT_KEY: event_context}, destiny=destiny
        )
        middleware.storage = FailingResource()
        middleware.events_isolation = FailingResource()

        key = middleware.resolve_key(bot.id, event_context, destiny=destiny)

        if context is None:
            assert key is None
        else:
            assert key == context.key

    def test_bot_id_cache(self):
        middleware = create_middleware(FSMStrategy.USER_IN_CHAT)
        first, second = MockedBot(token="42:TEST"), MockedBot(token="43:TEST")

        assert middleware.get_context(first, 1, 1).key.bot_id == 42
        assert middleware.get_context(first, 1, 1).key.bot_id == 42
        assert middleware.get_context(second, 1, 1).key.bot_id == 43
        assert middleware.resolve_context(first, 1, 1).key.bot_id == 42

    def test_get_context_override_is_used(self):
        class Custom(FSMContextMiddleware):
            def get_context(self, bot, chat_id, user_id, **kwargs):
                return super().get_context(
                    bot, chat_id, user_id, **{**kwargs, "destiny": "custom"}
                )

        middleware = Custom(storage=MemoryStorage(), events_isolation=DisabledEventIsolation())
        event_context = EventContext(chat=SUPERGROUP, user=USER)
        context = middleware.resolve_event_context(MockedBot(), {EVENT_CONTEXT_KEY: event_context})

        assert context is not None
        assert context.key.destiny == "custom"


def message_update(update_id: int, text: str = "hi", user_id: int = 100, chat_id: int = 1):
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(),
            chat=Chat(id=chat_id, type="private"),
            from_user=User(id=user_id, is_bot=False, first_name="Test"),
            text=text,
        ),
    )


POLL = Poll(
    id="1",
    question="?",
    options=[PollOption(persistent_id="o", text="a", voter_count=0)],
    total_voter_count=0,
    is_closed=False,
    is_anonymous=True,
    type="regular",
    allows_multiple_answers=False,
    allows_revoting=False,
    members_only=False,
)


async def wait_waiters(dispatcher: Dispatcher, count: int) -> None:
    """Wait until `count` updates queue behind the one that holds the (single) key."""
    isolation = dispatcher.fsm.events_isolation
    async with asyncio.timeout(1):
        while (
            not isolation._locks
            or len(next(iter(isolation._locks.values())).waiters or ()) < count
        ):
            await asyncio.sleep(0.001)


class TestIsolationScopeInDispatcher:
    async def test_nested_feed_update_raises_at_once(self, dispatcher: Dispatcher, bot: MockedBot):
        @dispatcher.message()
        async def handler(message: Message):
            async with asyncio.timeout(1):
                await dispatcher.feed_update(bot, message_update(2))

        with pytest.raises(RuntimeError, match="release_isolation"):
            async with asyncio.timeout(1):
                await dispatcher.feed_update(bot, message_update(1))
        assert dispatcher.fsm.events_isolation._locks == {}

    async def test_nested_feed_update_inside_release_isolation(
        self, dispatcher: Dispatcher, bot: MockedBot
    ):
        seen: list[str] = []

        @dispatcher.message()
        async def handler(message: Message, state: FSMContext):
            seen.append(message.text)
            if message.text == "outer":
                async with state.release_isolation():
                    await dispatcher.feed_update(bot, message_update(2, "inner"))

        async with asyncio.timeout(1):
            await dispatcher.feed_update(bot, message_update(1, "outer"))
        assert seen == ["outer", "inner"]
        assert dispatcher.fsm.events_isolation._locks == {}

    async def test_ask_and_wait(self, dispatcher: Dispatcher, bot: MockedBot):
        answer = asyncio.get_running_loop().create_future()
        order: list[str] = []

        @dispatcher.message()
        async def handler(message: Message, state: FSMContext):
            order.append(f"{message.text} start")
            if message.text == "A":
                async with state.release_isolation():
                    await answer
                order.append("A resumed")
                await asyncio.sleep(0.05)
            elif message.text == "B":
                answer.set_result("answer")
                await asyncio.sleep(0.05)  # holds the key while A queues to take it back
            order.append(f"{message.text} end")

        async with asyncio.timeout(1):
            first = asyncio.create_task(dispatcher.feed_update(bot, message_update(1, "A")))
            await turns()
            second = asyncio.create_task(dispatcher.feed_update(bot, message_update(2, "B")))
            await wait_waiters(dispatcher, 1)  # A is back in the queue
            third = asyncio.create_task(dispatcher.feed_update(bot, message_update(3, "C")))
            await asyncio.gather(first, second, third)

        assert answer.result() == "answer"
        # A queued before C arrived: it resumes first, C runs only after A returned
        assert order == [
            "A start",
            "B start",
            "B end",
            "A resumed",
            "A end",
            "C start",
            "C end",
        ]
        assert dispatcher.fsm.events_isolation._locks == {}

    async def test_update_queued_before_the_wait_ends_runs_first(
        self, dispatcher: Dispatcher, bot: MockedBot
    ):
        answer_ready = asyncio.Event()
        order: list[str] = []

        @dispatcher.message()
        async def handler(message: Message, state: FSMContext):
            order.append(f"{message.text} start")
            if message.text == "A":
                async with state.release_isolation():
                    await answer_ready.wait()
                order.append("A resumed")
            elif message.text == "B":
                await wait_waiters(dispatcher, 1)  # C is queued behind B
                answer_ready.set()
                await turns()

        async with asyncio.timeout(1):
            first = asyncio.create_task(dispatcher.feed_update(bot, message_update(1, "A")))
            await turns()
            second = asyncio.create_task(dispatcher.feed_update(bot, message_update(2, "B")))
            await turns()
            third = asyncio.create_task(dispatcher.feed_update(bot, message_update(3, "C")))
            await asyncio.gather(first, second, third)

        assert order == ["A start", "B start", "C start", "A resumed"]

    async def test_scope_for_updates_with_and_without_a_key(
        self, dispatcher: Dispatcher, bot: MockedBot
    ):
        scopes: dict[str, tuple[IsolationScope, FSMContext | None]] = {}

        @dispatcher.message()
        async def on_message(message: Message, isolation_scope: IsolationScope, state: FSMContext):
            scopes["message"] = (isolation_scope, state)

        @dispatcher.poll()
        async def on_poll(poll: Poll, isolation_scope: IsolationScope, **data):
            scopes["poll"] = (isolation_scope, data.get("state"))

        poll = POLL
        await dispatcher.feed_update(bot, message_update(1))
        await dispatcher.feed_update(bot, Update(update_id=2, poll=poll))

        scope, state = scopes["message"]
        assert state.scope is scope
        assert scope._isolation is dispatcher.fsm.events_isolation
        assert scope._handle is not None
        scope, state = scopes["poll"]
        assert state is None
        assert scope._isolation is None
        assert scope._handle is None

    async def test_hooks_run_lifo_inside_the_lock(self, dispatcher: Dispatcher, bot: MockedBot):
        order: list[str] = []
        go = asyncio.Event()

        @dispatcher.message()
        async def handler(message: Message, isolation_scope: IsolationScope):
            order.append(f"{message.text} handler")
            if message.text == "first":

                async def hook(name: str, pause: float = 0) -> None:
                    await asyncio.sleep(pause)
                    order.append(name)

                isolation_scope.add_release_hook(lambda: hook("hook1"))
                isolation_scope.add_release_hook(lambda: hook("hook2", 0.05))
                await go.wait()

        async with asyncio.timeout(2):
            first = asyncio.create_task(dispatcher.feed_update(bot, message_update(1, "first")))
            await turns()
            second = asyncio.create_task(dispatcher.feed_update(bot, message_update(2, "second")))
            await wait_waiters(dispatcher, 1)
            go.set()
            await asyncio.gather(first, second)

        assert order == ["first handler", "hook2", "hook1", "second handler"]

    async def test_failing_hook_is_logged_and_the_lock_released(
        self, dispatcher: Dispatcher, bot: MockedBot, caplog
    ):
        order: list[str] = []

        @dispatcher.message()
        async def handler(message: Message, isolation_scope: IsolationScope):
            order.append(message.text)
            if message.text == "first":

                async def good() -> None:
                    order.append("good")

                async def bad() -> None:
                    raise ValueError("boom")

                isolation_scope.add_release_hook(good)
                isolation_scope.add_release_hook(bad)
                await wait_waiters(dispatcher, 1)

        with caplog.at_level(logging.ERROR, logger="aiogram.fsm"):
            async with asyncio.timeout(2):
                first = asyncio.create_task(
                    dispatcher.feed_update(bot, message_update(1, "first"))
                )
                await turns()
                second = asyncio.create_task(
                    dispatcher.feed_update(bot, message_update(2, "second"))
                )
                await asyncio.gather(first, second)

        assert order == ["first", "good", "second"]
        records = [r for r in caplog.records if r.name == "aiogram.fsm"]
        assert len(records) == 1
        assert isinstance(records[0].exc_info[1], ValueError)
        assert dispatcher.fsm.events_isolation._locks == {}

    async def test_hooks_run_for_an_update_without_a_key(
        self, dispatcher: Dispatcher, bot: MockedBot
    ):
        ran: list[str] = []

        @dispatcher.poll()
        async def on_poll(poll: Poll, isolation_scope: IsolationScope):
            async def hook() -> None:
                ran.append("hook")

            isolation_scope.add_release_hook(hook)

        poll = POLL
        await dispatcher.feed_update(bot, Update(update_id=2, poll=poll))
        assert ran == ["hook"]

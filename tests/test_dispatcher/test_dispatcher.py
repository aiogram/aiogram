import asyncio
import datetime
import inspect
import logging
import signal
import time
import warnings
import weakref
from asyncio import Event
from collections import Counter
from contextlib import ExitStack, contextmanager, suppress
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from aiogram import Bot
from aiogram.dispatcher.dispatcher import Dispatcher
from aiogram.dispatcher.event.bases import UNHANDLED, SkipHandler
from aiogram.dispatcher.router import Router
from aiogram.fsm.storage.memory import DisabledEventIsolation, MemoryStorage, SimpleEventIsolation
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.methods import GetMe, GetUpdates, SendMessage, TelegramMethod
from aiogram.types import (
    BotSubscriptionUpdated,
    BusinessConnection,
    BusinessMessagesDeleted,
    CallbackQuery,
    Chat,
    ChatBoost,
    ChatBoostRemoved,
    ChatBoostSourceGiveaway,
    ChatBoostUpdated,
    ChatJoinRequest,
    ChatMemberMember,
    ChatMemberUpdated,
    ChosenInlineResult,
    InlineQuery,
    ManagedBotUpdated,
    Message,
    MessageGenerationStopped,
    MessageReactionCountUpdated,
    MessageReactionUpdated,
    PaidMediaPurchased,
    Poll,
    PollAnswer,
    PollOption,
    PreCheckoutQuery,
    ReactionCount,
    ReactionTypeCustomEmoji,
    SharedWidgetQuery,
    ShippingAddress,
    ShippingQuery,
    Update,
    User,
    WidgetQuery,
    WidgetQueryTypeData,
)
from aiogram.types.error_event import ErrorEvent
from tests.mocked_bot import MockedBot, bot_full_info


async def simple_message_handler(message: Message):
    await asyncio.sleep(0.2)
    return message.answer("ok")


async def invalid_message_handler(message: Message):
    await asyncio.sleep(0.2)
    raise Exception(42)


async def anext(ait):
    return await ait.__anext__()


@contextmanager
def polling_one_update_per_bot(dispatcher: Dispatcher, events: list[str], process_update, *bots):
    """
    Let each bot receive one update, handled by `process_update`, followed by a long poll
    that never returns, and record cancelling that long poll, shutdown and closing of
    bot sessions into `events`
    """

    async def listen_updates(bot, *_, **__):
        yield Update(update_id=bot.id)
        try:
            await Event().wait()
        except asyncio.CancelledError:
            events.append(f"polling stopped {bot.id}")
            raise

    @dispatcher.shutdown()
    async def on_shutdown():
        events.append("shutdown")

    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates",
                side_effect=listen_updates,
            )
        )
        stack.enter_context(
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update",
                side_effect=process_update,
            )
        )
        for bot in bots:
            stack.enter_context(
                patch.object(
                    bot.session,
                    "close",
                    side_effect=partial(events.append, f"session closed {bot.id}"),
                )
            )
        yield


RAW_UPDATE = {
    "update_id": 42,
    "message": {
        "message_id": 42,
        "date": 1582324717,
        "text": "test",
        "chat": {"id": 42, "type": "private"},
        "from": {"id": 42, "is_bot": False, "first_name": "Test"},
    },
}
UPDATE = Update(**RAW_UPDATE)


class TestDispatcher:
    def test_init(self):
        dp = Dispatcher()

        assert dp.update.handlers
        assert dp.update.handlers[0].callback == dp._listen_update
        assert dp.update.outer_middleware

    def test_init_args(self, bot: MockedBot):
        with pytest.raises(TypeError):
            Dispatcher(bot)
        with pytest.raises(TypeError):
            Dispatcher(storage=bot)

    def test_isolation_on_by_default(self):
        assert isinstance(Dispatcher().fsm.events_isolation, SimpleEventIsolation)
        disabled = DisabledEventIsolation()
        assert Dispatcher(events_isolation=disabled).fsm.events_isolation is disabled

    @pytest.mark.parametrize(
        ("kwargs", "warns"),
        [
            ({"storage": RedisStorage(redis=object())}, True),
            ({"storage": RedisStorage(redis=object()), "disable_fsm": True}, False),
            (
                {
                    "storage": RedisStorage(redis=object()),
                    "events_isolation": SimpleEventIsolation(),
                },
                False,
            ),
            ({"storage": MemoryStorage()}, False),
        ],
    )
    def test_in_process_isolation_warning(self, caplog, kwargs: dict[str, Any], warns: bool):
        caplog.set_level(logging.WARNING, logger="aiogram.fsm")
        Dispatcher(**kwargs)
        records = [r for r in caplog.records if r.name == "aiogram.fsm"]
        assert len(records) == warns
        if warns:
            assert "RedisStorage provides create_isolation()" in records[0].getMessage()

    def test_data_bind(self):
        dp = Dispatcher(foo=1)
        assert dp["foo"] == 1
        assert dp.get("bar") is None
        assert dp.get("bar", 42) == 42

    def test_data_is_read_only_through_item_access(self):
        dp = Dispatcher()
        with pytest.raises(TypeError):
            dp["foo"] = 1
        with pytest.raises(TypeError):
            del dp["foo"]
        assert "foo" not in dp.workflow_data

    def test_storage_property(self, dispatcher: Dispatcher):
        assert dispatcher.storage is dispatcher.fsm.storage

    def test_parent_router(self, dispatcher: Dispatcher):
        with pytest.raises(RuntimeError):
            dispatcher.parent_router = Router()
        assert dispatcher.parent_router is None
        parent = Router()
        dispatcher._parent_routers = (weakref.ref(parent),)
        assert dispatcher.parent_router is None

    async def test_feed_update(self, dispatcher: Dispatcher, bot: MockedBot):
        @dispatcher.message()
        async def my_handler(message: Message, **kwargs):
            assert "bot" in kwargs
            assert isinstance(kwargs["bot"], Bot)
            assert kwargs["bot"] == bot
            return message.text

        results_count = 0
        result = await dispatcher.feed_update(
            bot=bot,
            update=Update(
                update_id=42,
                message=Message(
                    message_id=42,
                    date=datetime.datetime.now(),
                    text="test",
                    chat=Chat(id=42, type="private"),
                    from_user=User(id=42, is_bot=False, first_name="Test"),
                ),
            ),
        )
        results_count += 1
        assert result == "test"

    async def test_feed_raw_update(self):
        dp = Dispatcher()
        bot = Bot("42:TEST")

        @dp.message()
        async def my_handler(message: Message):
            assert message.text == "test"
            return message.text

        result = await dp.feed_raw_update(
            bot=bot,
            update={
                "update_id": 42,
                "message": {
                    "message_id": 42,
                    "date": int(time.time()),
                    "text": "test",
                    "chat": {"id": 42, "type": "private"},
                    "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                },
            },
        )
        assert result == "test"

    async def test_feed_update_injects_dispatcher(self, dispatcher: Dispatcher, bot: MockedBot):
        seen = {}

        async def dispatcher_filter(message: Message, dispatcher: Dispatcher) -> bool:
            seen["filter"] = dispatcher
            return True

        @dispatcher.message(dispatcher_filter)
        async def my_handler(message: Message, dispatcher: Dispatcher):
            seen["handler"] = dispatcher
            return message.text

        result = await dispatcher.feed_update(bot=bot, update=UPDATE)
        assert result == "test"
        assert seen["filter"] is dispatcher
        assert seen["handler"] is dispatcher

    async def test_feed_update_dispatcher_kwarg_override(
        self, dispatcher: Dispatcher, bot: MockedBot
    ):
        sentinel = object()

        @dispatcher.message()
        async def my_handler(message: Message, dispatcher):
            return dispatcher

        result = await dispatcher.feed_update(bot=bot, update=UPDATE, dispatcher=sentinel)
        assert result is sentinel

    async def test_feed_update_dispatcher_workflow_data_override(self, bot: MockedBot):
        sentinel = object()
        dp = Dispatcher(dispatcher=sentinel)

        @dp.message()
        async def my_handler(message: Message, dispatcher):
            return dispatcher

        result = await dp.feed_update(bot=bot, update=UPDATE)
        assert result is sentinel

    async def test_feed_update_polling_parity(self, dispatcher: Dispatcher, bot: MockedBot):
        @dispatcher.message()
        async def my_handler(message: Message, dispatcher):
            return dispatcher

        # same kwargs as _run_polling passes (dispatcher.py workflow_data)
        result = await dispatcher.feed_update(
            bot=bot, update=UPDATE, dispatcher=dispatcher, bots=[bot]
        )
        assert result is dispatcher

    @pytest.mark.parametrize("allowed", [True, False])
    async def test_feed_update_checks_update_root_filters(self, bot: MockedBot, allowed: bool):
        dp = Dispatcher()
        calls = []

        @dp.update.outer_middleware()
        async def outer(handler, event, data):
            calls.append("outer")
            return await handler(event, data)

        dp.update.filter(lambda update: {"role": "owner"} if allowed else False)

        @dp.message()
        async def my_handler(message: Message, role: str):
            calls.append(role)
            return message.text

        result = await dp.feed_update(bot=bot, update=UPDATE)
        if allowed:
            assert result == "test"
            assert calls == ["outer", "owner"]
        else:
            assert result is UNHANDLED
            assert calls == ["outer"]

    @pytest.mark.parametrize("allowed", [True, False])
    async def test_update_root_filters_polling_and_webhook(self, bot: MockedBot, allowed: bool):
        dp = Dispatcher()
        dp.update.filter(lambda update: allowed)
        dp.message.register(simple_message_handler)

        assert await dp._process_update(bot=bot, update=UPDATE, call_answer=False) is allowed

        response = await dp.feed_webhook_update(bot, RAW_UPDATE)
        assert isinstance(response, TelegramMethod) is allowed

    async def test_listen_updates(self, bot: MockedBot):
        dispatcher = Dispatcher()
        bot.add_result_for(
            GetUpdates, ok=True, result=[Update(update_id=update_id) for update_id in range(42)]
        )
        index = 0
        async for update in dispatcher._listen_updates(bot=bot):
            assert update.update_id == index
            index += 1
            if index == 42:
                break
        assert index == 42

    async def test_listen_update_with_error(self, bot: MockedBot):
        dispatcher = Dispatcher()
        listen = dispatcher._listen_updates(bot=bot)
        bot.add_result_for(
            GetUpdates, ok=True, result=[Update(update_id=update_id) for update_id in range(42)]
        )
        bot.add_result_for(GetUpdates, ok=False, error_code=500, description="restarting")
        with patch(
            "aiogram.utils.backoff.Backoff.asleep",
            new_callable=AsyncMock,
        ) as mocked_asleep:
            assert isinstance(await anext(listen), Update)
            assert mocked_asleep.awaited

    async def test_silent_call_request(self, bot: MockedBot, caplog):
        dispatcher = Dispatcher()
        bot.add_result_for(SendMessage, ok=False, error_code=400, description="Kaboom")
        await dispatcher.silent_call_request(bot, SendMessage(chat_id=42, text="test"))
        log_records = [rec.message for rec in caplog.records]
        assert len(log_records) == 1
        assert "Failed to make answer" in log_records[0]

    async def test_process_update_empty(self, bot: MockedBot):
        dispatcher = Dispatcher()

        with pytest.warns(RuntimeWarning, match="Detected unknown update type"):
            result = await dispatcher._process_update(bot=bot, update=Update(update_id=42))
            assert not result

    async def test_process_update_handled(self, bot: MockedBot):
        dispatcher = Dispatcher()

        @dispatcher.update()
        async def update_handler(update: Update):
            pass

        with pytest.warns(RuntimeWarning, match="Detected unknown update type"):
            assert await dispatcher._process_update(bot=bot, update=Update(update_id=42))

    @pytest.mark.parametrize(
        "event_type,update,has_chat,has_user",
        [
            pytest.param(
                "message",
                Update(
                    update_id=42,
                    message=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "edited_message",
                Update(
                    update_id=42,
                    edited_message=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="edited test",
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "channel_post",
                Update(
                    update_id=42,
                    channel_post=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=-42, type="private"),
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "edited_channel_post",
                Update(
                    update_id=42,
                    edited_channel_post=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=-42, type="private"),
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "inline_query",
                Update(
                    update_id=42,
                    inline_query=InlineQuery(
                        id="query id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        query="query",
                        offset="offser",
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "chosen_inline_result",
                Update(
                    update_id=42,
                    chosen_inline_result=ChosenInlineResult(
                        result_id="result id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        query="query",
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "callback_query",
                Update(
                    update_id=42,
                    callback_query=CallbackQuery(
                        id="query id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        chat_instance="instance",
                        data="placeholder",
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "callback_query",
                Update(
                    update_id=42,
                    callback_query=CallbackQuery(
                        id="query id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        chat_instance="instance",
                        data="placeholder",
                        message=Message(
                            message_id=42,
                            date=datetime.datetime.now(),
                            text="test",
                            chat=Chat(id=42, type="private"),
                            from_user=User(id=42, is_bot=False, first_name="Test"),
                        ),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "shipping_query",
                Update(
                    update_id=42,
                    shipping_query=ShippingQuery(
                        id="id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        invoice_payload="payload",
                        shipping_address=ShippingAddress(
                            country_code="placeholder",
                            state="placeholder",
                            city="placeholder",
                            street_line1="placeholder",
                            street_line2="placeholder",
                            post_code="placeholder",
                        ),
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "pre_checkout_query",
                Update(
                    update_id=42,
                    pre_checkout_query=PreCheckoutQuery(
                        id="query id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        currency="BTC",
                        total_amount=1,
                        invoice_payload="payload",
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "poll",
                Update(
                    update_id=42,
                    poll=Poll(
                        id="poll id",
                        question="Q?",
                        options=[
                            PollOption(persistent_id="1", text="A1", voter_count=2),
                            PollOption(persistent_id="2", text="A2", voter_count=3),
                        ],
                        is_closed=False,
                        is_anonymous=False,
                        type="quiz",
                        allows_multiple_answers=False,
                        allows_revoting=False,
                        members_only=False,
                        total_voter_count=0,
                        correct_option_id=1,
                    ),
                ),
                False,
                False,
            ),
            pytest.param(
                "poll_answer",
                Update(
                    update_id=42,
                    poll_answer=PollAnswer(
                        poll_id="poll id",
                        user=User(id=42, is_bot=False, first_name="Test"),
                        option_ids=[42],
                        option_persistent_ids=["1"],
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "my_chat_member",
                Update(
                    update_id=42,
                    my_chat_member=ChatMemberUpdated(
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        date=datetime.datetime.now(),
                        old_chat_member=ChatMemberMember(
                            user=User(id=42, is_bot=False, first_name="Test")
                        ),
                        new_chat_member=ChatMemberMember(
                            user=User(id=42, is_bot=False, first_name="Test")
                        ),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "chat_member",
                Update(
                    update_id=42,
                    chat_member=ChatMemberUpdated(
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        date=datetime.datetime.now(),
                        old_chat_member=ChatMemberMember(
                            user=User(id=42, is_bot=False, first_name="Test")
                        ),
                        new_chat_member=ChatMemberMember(
                            user=User(id=42, is_bot=False, first_name="Test")
                        ),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "chat_join_request",
                Update(
                    update_id=42,
                    chat_join_request=ChatJoinRequest(
                        chat=Chat(id=-42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        user_chat_id=42,
                        date=datetime.datetime.now(),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "message_reaction",
                Update(
                    update_id=42,
                    message_reaction=MessageReactionUpdated(
                        chat=Chat(id=-42, type="channel"),
                        message_id=12345,
                        user=User(id=42, is_bot=False, first_name="Test"),
                        date=datetime.datetime.now(),
                        old_reaction=[],
                        new_reaction=[ReactionTypeCustomEmoji(custom_emoji_id="qwerty")],
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "message_reaction_count",
                Update(
                    update_id=42,
                    message_reaction_count=MessageReactionCountUpdated(
                        chat=Chat(id=-42, type="channel"),
                        message_id=12345,
                        date=datetime.datetime.now(),
                        reactions=[
                            ReactionCount(
                                type=ReactionTypeCustomEmoji(custom_emoji_id="qwerty"),
                                total_count=123,
                            ),
                        ],
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "chat_boost",
                Update(
                    update_id=42,
                    chat_boost=ChatBoostUpdated(
                        chat=Chat(id=-42, type="channel"),
                        boost=ChatBoost(
                            boost_id="qwerty",
                            add_date=datetime.datetime.now(),
                            expiration_date=datetime.datetime.now(),
                            source=ChatBoostSourceGiveaway(
                                giveaway_message_id=77,
                            ),
                        ),
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "removed_chat_boost",
                Update(
                    update_id=42,
                    removed_chat_boost=ChatBoostRemoved(
                        chat=Chat(id=-42, type="channel"),
                        boost_id="qwerty",
                        remove_date=datetime.datetime.now(),
                        source=ChatBoostSourceGiveaway(
                            giveaway_message_id=77,
                        ),
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "deleted_business_messages",
                Update(
                    update_id=42,
                    deleted_business_messages=BusinessMessagesDeleted(
                        chat=Chat(id=-42, type="private"),
                        business_connection_id="qwerty",
                        message_ids=[1, 2, 3],
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "business_connection",
                Update(
                    update_id=42,
                    business_connection=BusinessConnection(
                        id="qwerty",
                        user=User(id=42, is_bot=False, first_name="Test"),
                        user_chat_id=42,
                        date=datetime.datetime.now(),
                        can_reply=True,
                        is_enabled=True,
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "edited_business_message",
                Update(
                    update_id=42,
                    edited_business_message=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "business_message",
                Update(
                    update_id=42,
                    business_message=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "purchased_paid_media",
                Update(
                    update_id=42,
                    purchased_paid_media=PaidMediaPurchased(
                        paid_media_payload="payload",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "managed_bot",
                Update(
                    update_id=42,
                    managed_bot=ManagedBotUpdated(
                        user=User(id=42, is_bot=False, first_name="Test"),
                        bot_user=User(id=100, is_bot=True, first_name="ManagedBot"),
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "guest_message",
                Update(
                    update_id=42,
                    guest_message=Message(
                        message_id=42,
                        date=datetime.datetime.now(),
                        text="test",
                        chat=Chat(id=42, type="private"),
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "subscription",
                Update(
                    update_id=42,
                    subscription=BotSubscriptionUpdated(
                        user=User(id=42, is_bot=False, first_name="Test"),
                        invoice_payload="payload",
                        state="canceled",
                    ),
                ),
                False,
                True,
            ),
            pytest.param(
                "stopped_message_generation",
                Update(
                    update_id=42,
                    stopped_message_generation=MessageGenerationStopped(
                        chat=Chat(id=42, type="private"),
                        draft_id=1,
                    ),
                ),
                True,
                False,
            ),
            pytest.param(
                "widget_query",
                Update(
                    update_id=42,
                    widget_query=WidgetQuery(
                        id="id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        chat_instance="instance",
                        type=WidgetQueryTypeData(),
                        data="data",
                        chat=Chat(id=42, type="private"),
                        message_id=42,
                    ),
                ),
                True,
                True,
            ),
            pytest.param(
                "shared_widget_query",
                Update(
                    update_id=42,
                    shared_widget_query=SharedWidgetQuery(
                        id="id",
                        from_user=User(id=42, is_bot=False, first_name="Test"),
                        type=WidgetQueryTypeData(),
                        data="data",
                        widget_id="widget",
                    ),
                ),
                False,
                True,
            ),
        ],
    )
    async def test_listen_update(
        self,
        event_type: str,
        update: Update,
        has_chat: bool,
        has_user: bool,
        bot: MockedBot,
    ):
        router = Dispatcher()
        observer = router.observers[event_type]

        @observer()
        async def my_handler(event: Any, **kwargs: Any):
            assert event.model_dump(exclude_defaults=True) == getattr(
                update, event_type
            ).model_dump(exclude_defaults=True)
            event_context = kwargs["event_context"]
            if has_chat:
                assert event_context.chat
            if has_user:
                assert event_context.user
            assert not kwargs.keys() & {"event_from_user", "event_chat", "event_thread_id"}
            return kwargs

        result = await router.feed_update(bot, update, test="PASS")
        assert isinstance(result, dict)
        assert result["event_update"].model_dump(exclude_defaults=True) == update.model_dump(
            exclude_defaults=True
        )
        assert result["event_router"] == router
        assert result["test"] == "PASS"

    async def test_listen_unknown_update(self):
        dp = Dispatcher()
        pattern = "Detected unknown update type"
        with pytest.raises(SkipHandler), pytest.warns(RuntimeWarning, match=pattern) as record:
            await dp._listen_update(Update(update_id=42))
            if not record:
                pytest.fail("Expected 'Detected unknown update type' warning.")

    async def test_listen_unknown_update_warning_text_is_constant(self, caplog):
        dp = Dispatcher()
        caplog.set_level(logging.DEBUG, logger="aiogram.event")
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")
            for update_id in (1, 2):
                with pytest.raises(SkipHandler):
                    await dp._listen_update(Update(update_id=update_id, pad="x" * update_id))

        # A constant text is stored once in the warning registry, whatever the update
        assert len({str(item.message) for item in record}) == 1
        assert "pad" not in str(record[0].message)
        bodies = [r.getMessage() for r in caplog.records if r.name == "aiogram.event"]
        assert len(bodies) == 2
        assert "update_id=2" in bodies[1]
        assert "xx" in bodies[1]

    @pytest.mark.parametrize("handle_raw", ["feed_raw_update", "feed_webhook_update"])
    async def test_invalid_update_is_skipped_and_reported(
        self, bot: MockedBot, caplog, handle_raw: str
    ):
        dp = Dispatcher(test="PASS")
        seen: list[tuple[ErrorEvent, dict[str, Any]]] = []

        @dp.message()
        async def message_handler(message: Message):
            pytest.fail("Invalid update must not reach the handlers")

        @dp.errors()
        async def errors_handler(event: ErrorEvent, **kwargs: Any):
            seen.append((event, kwargs))

        update = {
            "update_id": 42,
            "message": {
                "message_id": 1,
                "date": 1,
                "chat": {"id": 1, "type": "private"},
                "photo": [{}] * 100,
            },
        }
        result = await getattr(dp, handle_raw)(bot, update, extra="value")

        assert result is (UNHANDLED if handle_raw == "feed_raw_update" else None)
        [(event, kwargs)] = seen
        assert event.update == Update(update_id=42)
        assert isinstance(event.exception, ValidationError)
        assert kwargs["bot"] is bot
        assert kwargs["dispatcher"] is dp
        assert kwargs["test"] == "PASS"
        assert kwargs["extra"] == "value"
        [record] = [r for r in caplog.records if r.name == "aiogram.webhook"]
        assert record.levelno == logging.ERROR
        # One item per list: the first invalid photo, not all 100 of them
        assert record.getMessage() == (
            f"Update id=42 is skipped because it can't be validated by bot id={bot.id}: "
            "4 validation errors, first: missing at ('message', 'photo', 0, 'file_id')"
        )

    @pytest.mark.parametrize(
        "update", [[], {"update_id": "x"}, {"update_id": True, "message": []}]
    )
    async def test_invalid_update_without_update_id_is_only_logged(
        self, bot: MockedBot, caplog, update: Any
    ):
        dp = Dispatcher()

        @dp.errors()
        async def errors_handler(event: ErrorEvent):
            pytest.fail("No update to report without update_id")

        assert await dp.feed_webhook_update(bot, update) is None
        [record] = [r for r in caplog.records if r.name == "aiogram.webhook"]
        assert record.getMessage().startswith("Update id=None is skipped")

    async def test_invalid_update_with_slow_error_handler_answers_in_time(self, bot: MockedBot):
        dp = Dispatcher()
        finished = Event()

        @dp.errors()
        async def errors_handler(event: ErrorEvent):
            await asyncio.sleep(0.2)
            finished.set()

        with pytest.warns(RuntimeWarning, match="Detected slow response into webhook"):
            # The answer must not wait for the errors handlers past the deadline
            response = await asyncio.wait_for(
                dp.feed_webhook_update(bot, {"update_id": 42, "message": []}, _timeout=0.01),
                timeout=0.1,
            )
            assert response is None
            await asyncio.wait_for(finished.wait(), timeout=1)
            await asyncio.sleep(0)

    async def test_invalid_update_with_failing_error_handler(self, bot: MockedBot, caplog):
        dp = Dispatcher()

        @dp.errors()
        async def errors_handler(event: ErrorEvent):
            msg = "boom"
            raise RuntimeError(msg)

        assert await dp.feed_webhook_update(bot, {"update_id": 42, "message": []}) is None
        [record] = [r for r in caplog.records if r.name == "aiogram.event"]
        assert "Error handler failed for skipped update id=42" in record.getMessage()
        assert record.exc_info[0] is RuntimeError
        # Nothing chains the validation error to the handler's exception
        assert record.exc_info[1].__context__ is None

    async def test_listen_unhandled_update(self):
        dp = Dispatcher()
        observer = dp.observers["message"]

        @observer(lambda event: False)
        async def handler(event: Any):
            pass

        response = await dp._listen_update(
            Update(
                update_id=42,
                poll=Poll(
                    id="poll id",
                    question="Q?",
                    options=[
                        PollOption(persistent_id="1", text="A1", voter_count=2),
                        PollOption(persistent_id="2", text="A2", voter_count=3),
                    ],
                    is_closed=False,
                    is_anonymous=False,
                    type="quiz",
                    allows_multiple_answers=False,
                    allows_revoting=False,
                    members_only=False,
                    total_voter_count=0,
                    correct_option_id=0,
                ),
            )
        )
        assert response is UNHANDLED

    async def test_nested_router_listen_update(self, bot: MockedBot):
        dp = Dispatcher()
        router0 = Router()
        router1 = Router()
        dp.include_router(router0)
        router0.include_router(router1)
        observer = router1.message

        @observer()
        async def my_handler(event: Message, **kwargs: Any):
            return kwargs

        update = Update(
            update_id=42,
            message=Message(
                message_id=42,
                date=datetime.datetime.now(),
                text="test",
                chat=Chat(id=42, type="private"),
                from_user=User(id=42, is_bot=False, first_name="Test"),
            ),
        )
        result = await dp.feed_update(bot, update, test="PASS")
        assert isinstance(result, dict)
        assert result["event_update"].model_dump(exclude_defaults=True) == update.model_dump(
            exclude_defaults=True
        )
        assert result["event_router"] == router1
        assert result["test"] == "PASS"

    async def test_nested_router_middleware_resolution(self, bot: MockedBot):
        counter = Counter()

        def mw(type_: str, inject_data: dict):
            async def middleware(h, event, data):
                counter[type_] += 1
                data.update(inject_data)
                return await h(event, data)

            return middleware

        async def handler(event, foo, bar, baz, fizz, buzz):
            counter["child.handler"] += 1

        root = Dispatcher()
        child = Router()

        root.message.outer_middleware(mw("root.outer_middleware", {"foo": True}))
        root.message.middleware(mw("root.middleware", {"bar": None}))
        child.message.outer_middleware(mw("child.outer_middleware", {"fizz": 42}))
        child.message.middleware(mw("child.middleware", {"buzz": -42}))
        child.message.register(handler)

        root.include_router(child)
        await root.feed_update(
            bot=bot,
            update=Update(
                update_id=42,
                message=Message(
                    message_id=42,
                    date=datetime.datetime.fromtimestamp(0),
                    chat=Chat(id=-42, type="group"),
                ),
            ),
            baz=...,
        )

        assert counter["root.outer_middleware"] == 1
        assert counter["root.middleware"] == 1
        assert counter["child.outer_middleware"] == 1
        assert counter["child.middleware"] == 1
        assert counter["child.handler"] == 1

    async def test_process_update_call_request(self, bot: MockedBot):
        dispatcher = Dispatcher()

        @dispatcher.update()
        async def message_handler(update: Update):
            return GetMe()

        dispatcher.update.handlers.reverse()

        with patch(
            "aiogram.dispatcher.dispatcher.Dispatcher.silent_call_request",
            new_callable=AsyncMock,
        ) as mocked_silent_call_request:
            await dispatcher._process_update(bot=bot, update=Update(update_id=42))
            mocked_silent_call_request.assert_awaited()

    async def test_process_update_exception(self, bot: MockedBot, caplog):
        dispatcher = Dispatcher()

        @dispatcher.update()
        async def update_handler(update: Update):
            raise Exception("Kaboom!")

        with pytest.warns(RuntimeWarning, match="Detected unknown update type"):
            assert await dispatcher._process_update(bot=bot, update=Update(update_id=42))

        log_records = [rec.message for rec in caplog.records]
        assert len(log_records) == 1
        assert "Cause exception while process update" in log_records[0]

    @pytest.mark.parametrize("as_task", [True, False])
    async def test_polling(self, bot: MockedBot, as_task: bool):
        dispatcher = Dispatcher()

        async def _mock_updates(*_):
            yield Update(update_id=42)

        with (
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update", new_callable=AsyncMock
            ) as mocked_process_update,
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates"
            ) as patched_listen_updates,
        ):
            patched_listen_updates.return_value = _mock_updates()
            await dispatcher._polling(bot=bot, handle_as_tasks=as_task)
            if as_task:
                pass
            else:
                mocked_process_update.assert_awaited()

    @pytest.mark.parametrize(
        "handle_as_tasks,tasks_concurrency_limit,should_create_semaphore",
        [
            (True, 10, True),
            (True, None, False),
            (False, 10, False),
            (False, None, False),
        ],
    )
    async def test_polling_with_semaphore(
        self,
        bot: MockedBot,
        handle_as_tasks: bool,
        tasks_concurrency_limit: int,
        should_create_semaphore: bool,
    ):
        """Test that semaphore is created only when handle_as_tasks=True and tasks_concurrency_limit is not None"""
        dispatcher = Dispatcher()

        async def _mock_updates(*_):
            yield Update(update_id=42)

        with (
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update", new_callable=AsyncMock
            ),
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates"
            ) as patched_listen_updates,
            patch("asyncio.Semaphore") as mocked_semaphore,
        ):
            patched_listen_updates.return_value = _mock_updates()

            # Set up the mock semaphore
            if should_create_semaphore:
                mock_semaphore_instance = AsyncMock()
                mock_semaphore_instance.acquire.return_value = asyncio.Future()
                mock_semaphore_instance.acquire.return_value.set_result(None)
                mocked_semaphore.return_value = mock_semaphore_instance

            await dispatcher._polling(
                bot=bot,
                handle_as_tasks=handle_as_tasks,
                tasks_concurrency_limit=tasks_concurrency_limit,
            )

            if should_create_semaphore:
                mocked_semaphore.assert_called_once_with(tasks_concurrency_limit)
            else:
                mocked_semaphore.assert_not_called()

    async def test_process_with_semaphore(self):
        """Test that _process_with_semaphore correctly processes updates and releases the semaphore"""
        dispatcher = Dispatcher()

        # Create a real coroutine for handle_update
        async def mock_handle_update():
            return "test result"

        # Create a mock for the semaphore
        semaphore = AsyncMock()
        semaphore.release = AsyncMock()

        # Call the _process_with_semaphore method
        await dispatcher._process_with_semaphore(mock_handle_update(), semaphore)

        # Verify that semaphore.release was called, which indicates that the coroutine was awaited
        semaphore.release.assert_called_once()

    async def test_process_with_semaphore_exception(self):
        """Test that _process_with_semaphore releases the semaphore even if an exception occurs"""
        dispatcher = Dispatcher()

        # Create a real coroutine that raises an exception
        async def mock_handle_update_with_exception():
            raise Exception("Test exception")

        # Create a mock for the semaphore
        semaphore = AsyncMock()
        semaphore.release = AsyncMock()

        # Call the _process_with_semaphore method and expect an exception
        with pytest.raises(Exception, match="Test exception"):
            await dispatcher._process_with_semaphore(
                mock_handle_update_with_exception(), semaphore
            )

        # Verify that semaphore.release was called even though an exception occurred
        semaphore.release.assert_called_once()

    async def test_concurrent_updates_limit(self, bot: MockedBot):
        """Test that concurrent updates are limited when using the semaphore"""
        dispatcher = Dispatcher()
        tasks_concurrency_limit = 2

        # Create a real semaphore for this test
        semaphore = asyncio.Semaphore(tasks_concurrency_limit)

        # Create a list to track when updates are processed
        processed_updates = []

        async def mock_process_update(*args, **kwargs):
            # Record that an update is being processed
            update_id = len(processed_updates)
            processed_updates.append(f"start_{update_id}")
            # Simulate some processing time
            await asyncio.sleep(0.1)
            processed_updates.append(f"end_{update_id}")
            return True

        # Create mock updates
        async def _mock_updates(*_):
            for i in range(5):  # Send 5 updates
                yield Update(update_id=i)

        with (
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update",
                side_effect=mock_process_update,
            ),
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates"
            ) as patched_listen_updates,
            patch(
                "asyncio.Semaphore",
                return_value=semaphore,
            ),
        ):
            patched_listen_updates.return_value = _mock_updates()

            # Start polling with concurrent_updates_limit
            polling_task = asyncio.create_task(
                dispatcher._polling(
                    bot=bot, handle_as_tasks=True, tasks_concurrency_limit=tasks_concurrency_limit
                )
            )

            # Wait longer for all updates to be processed
            await asyncio.sleep(0.6)

            # Cancel the polling task
            polling_task.cancel()
            with suppress(asyncio.CancelledError):
                await polling_task

            # Check that at most concurrent_updates_limit updates were being processed at the same time
            # This is a bit tricky to test precisely, but we can check that we have the expected number
            # of start/end pairs in the processed_updates list
            starts = [item for item in processed_updates if item.startswith("start_")]
            ends = [item for item in processed_updates if item.startswith("end_")]

            # We should have an equal number of starts and ends
            assert len(starts) == len(ends)

            # The semaphore should have been acquired and released the same number of times
            assert semaphore._value == tasks_concurrency_limit

    @pytest.mark.parametrize("cancel_handler", [False, True])
    async def test_polling_cancel_while_waiting_for_semaphore(
        self, bot: MockedBot, cancel_handler: bool
    ):
        dispatcher = Dispatcher()
        waiting = Event()
        started = Event()
        release = Event()
        coroutines = []
        process_update = dispatcher._process_update

        class ObservedSemaphore(asyncio.Semaphore):
            async def acquire(self):
                if self.locked():
                    waiting.set()
                return await super().acquire()

        semaphore = ObservedSemaphore(1)

        @dispatcher.message()
        async def handler(message: Message):
            started.set()
            await release.wait()

        async def updates(*args, **kwargs):
            for update_id in range(2):
                yield UPDATE.model_copy(update={"update_id": update_id})

        def track_process_update(**kwargs):
            coroutine = process_update(**kwargs)
            coroutines.append(coroutine)
            return coroutine

        with (
            patch.object(dispatcher, "_listen_updates", new=updates),
            patch.object(dispatcher, "_process_update", new=track_process_update),
            patch("asyncio.Semaphore", return_value=semaphore),
        ):
            polling = asyncio.create_task(dispatcher._polling(bot, tasks_concurrency_limit=1))
            try:
                await asyncio.wait_for(waiting.wait(), timeout=2)
                await asyncio.wait_for(started.wait(), timeout=2)
                assert len(semaphore._waiters) == 1
                assert not semaphore._waiters[0].done()

                polling.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await polling

                assert len(coroutines) == 1
                assert inspect.getcoroutinestate(coroutines[0]) == inspect.CORO_SUSPENDED
                assert len(dispatcher._handle_update_tasks) == 1
                assert semaphore.locked()
            finally:
                polling.cancel()
                with suppress(asyncio.CancelledError):
                    await polling
                handler_tasks = list(dispatcher._handle_update_tasks)
                release.set()
                if cancel_handler:
                    for task in handler_tasks:
                        task.cancel()
                await asyncio.gather(*handler_tasks, return_exceptions=True)
                for coroutine in coroutines:
                    coroutine.close()

        assert semaphore._value == 1
        assert not dispatcher._handle_update_tasks
        assert all(task.cancelled() == cancel_handler for task in handler_tasks)

    async def test_exception_handler_catch_exceptions(self, bot: MockedBot):
        dp = Dispatcher()
        router = Router()
        dp.include_router(router)

        class CustomException(Exception):
            pass

        @router.message()
        async def message_handler(message: Message):
            raise CustomException("KABOOM")

        update = Update(
            update_id=42,
            message=Message(
                message_id=42,
                date=datetime.datetime.now(),
                text="test",
                chat=Chat(id=42, type="private"),
                from_user=User(id=42, is_bot=False, first_name="Test"),
            ),
        )
        with pytest.raises(CustomException, match="KABOOM"):
            await dp.feed_update(bot, update)

        @router.errors()
        async def error_handler(event: ErrorEvent):
            return "KABOOM"

        response = await dp.feed_update(bot, update)
        assert response == "KABOOM"

        @dp.errors()
        async def root_error_handler(event: ErrorEvent):
            return event.exception

        response = await dp.feed_update(bot, update)

        assert isinstance(response, CustomException)
        assert str(response) == "KABOOM"

    async def test_start_polling(self, bot: MockedBot):
        dispatcher = Dispatcher()
        dispatcher.workflow_data["bot"] = 42
        with pytest.raises(
            ValueError, match="At least one bot instance is required to start polling"
        ):
            await dispatcher.start_polling()
        with pytest.raises(
            ValueError,
            match="Keyword argument 'bot' is not acceptable, "
            "the bot instance should be passed as positional argument",
        ):
            await dispatcher.start_polling(bot, bot=bot)

        bot.add_result_for(
            GetMe, ok=True, result=bot_full_info(first_name="The bot", username="tbot")
        )

        async def _mock_updates(*_):
            yield Update(update_id=42)

        with (
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update", new_callable=AsyncMock
            ) as mocked_process_update,
            patch(
                "aiogram.dispatcher.router.Router.emit_startup", new_callable=AsyncMock
            ) as mocked_emit_startup,
            patch(
                "aiogram.dispatcher.router.Router.emit_shutdown", new_callable=AsyncMock
            ) as mocked_emit_shutdown,
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates"
            ) as patched_listen_updates,
        ):
            patched_listen_updates.return_value = _mock_updates()
            await dispatcher.start_polling(bot)

            mocked_emit_startup.assert_awaited()
            mocked_process_update.assert_awaited()
            mocked_emit_shutdown.assert_awaited()
            assert dispatcher.workflow_data["bot"] == 42
            assert mocked_emit_shutdown.call_args.kwargs["bot"] == bot

    async def test_stop_polling(self):
        dispatcher = Dispatcher()
        with pytest.raises(RuntimeError):
            await dispatcher.stop_polling()

        assert not dispatcher._stop_signal
        assert not dispatcher._stopped_signal
        with patch("asyncio.locks.Event.wait", new_callable=AsyncMock) as mocked_wait:
            async with dispatcher._running_lock:
                await dispatcher.stop_polling()
                assert not dispatcher._stop_signal

                dispatcher._stop_signal = Event()
                dispatcher._stopped_signal = Event()
                await dispatcher.stop_polling()
                assert dispatcher._stop_signal.is_set()
                mocked_wait.assert_awaited()

    async def test_signal_stop_polling(self):
        dispatcher = Dispatcher()
        with patch("asyncio.locks.Event.set") as mocked_set:
            dispatcher._signal_stop_polling(signal.SIGINT)
            mocked_set.assert_not_called()

            async with dispatcher._running_lock:
                dispatcher._signal_stop_polling(signal.SIGINT)
                mocked_set.assert_not_called()

                dispatcher._stop_signal = Event()
                dispatcher._stopped_signal = Event()
                dispatcher._signal_stop_polling(signal.SIGINT)
                mocked_set.assert_called()

    async def test_stop_polling_by_method(self, bot: MockedBot):
        dispatcher = Dispatcher()
        bot.add_result_for(
            GetMe, ok=True, result=bot_full_info(first_name="The bot", username="tbot")
        )
        running = Event()

        async def _mock_updates(*_):
            running.set()
            while True:
                yield Update(update_id=42)
                await asyncio.sleep(1)

        with (
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._process_update", new_callable=AsyncMock
            ) as mocked_process_update,
            patch(
                "aiogram.dispatcher.dispatcher.Dispatcher._listen_updates",
                return_value=_mock_updates(),
            ),
        ):
            task = asyncio.ensure_future(dispatcher.start_polling(bot))
            await running.wait()

            assert not dispatcher._stop_signal.is_set()
            assert not dispatcher._stopped_signal.is_set()

            await dispatcher.stop_polling()
            assert dispatcher._stop_signal.is_set()
            assert dispatcher._stopped_signal.is_set()
            assert not task.exception()

            mocked_process_update.assert_awaited()

    @pytest.mark.skip("Stopping by signal should also be tested as the same as stopping by method")
    async def test_stop_polling_by_signal(self, bot: MockedBot):
        pass

    @pytest.mark.parametrize("stop_by_signal", [False, True])
    @pytest.mark.parametrize("tasks_concurrency_limit", [None, 1])
    async def test_start_polling_waits_for_update_tasks(
        self,
        bot: MockedBot,
        caplog,
        stop_by_signal: bool,
        tasks_concurrency_limit: int | None,
    ):
        caplog.set_level(logging.INFO, logger="aiogram.dispatcher")
        dispatcher = Dispatcher()
        events: list[str] = []
        started = Event()

        async def process_update(*_, **__):
            events.append("handler started")
            started.set()
            await asyncio.sleep(0.1)
            events.append("handler finished")
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            polling = asyncio.create_task(
                dispatcher.start_polling(
                    bot,
                    handle_signals=False,
                    tasks_concurrency_limit=tasks_concurrency_limit,
                    tasks_shutdown_timeout=5,
                )
            )
            await started.wait()
            if stop_by_signal:
                dispatcher._signal_stop_polling(signal.SIGTERM)
                await polling
            else:
                await dispatcher.stop_polling()
                assert polling.done()

        assert events == [
            "handler started",
            f"polling stopped {bot.id}",
            "handler finished",
            "shutdown",
            f"session closed {bot.id}",
        ]
        assert not dispatcher._handle_update_tasks
        assert "Waiting up to 5 seconds for 1 update(s) to be handled" in caplog.text
        assert "were not handled" not in caplog.text

    @pytest.mark.parametrize("tasks_shutdown_timeout", [0, 0.05])
    async def test_start_polling_cancels_update_tasks_after_timeout(
        self, bot: MockedBot, caplog, tasks_shutdown_timeout: float
    ):
        dispatcher = Dispatcher()
        events: list[str] = []
        started = Event()

        async def process_update(*_, **__):
            events.append("handler started")
            started.set()
            try:
                await Event().wait()
            except asyncio.CancelledError:
                events.append("handler cancelled")
                raise

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            polling = asyncio.create_task(
                dispatcher.start_polling(
                    bot, handle_signals=False, tasks_shutdown_timeout=tasks_shutdown_timeout
                )
            )
            await started.wait()
            await dispatcher.stop_polling()
            assert polling.done()

        assert events == [
            "handler started",
            f"polling stopped {bot.id}",
            "handler cancelled",
            "shutdown",
            f"session closed {bot.id}",
        ]
        assert not dispatcher._handle_update_tasks
        assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
            f"1 update(s) were not handled within {tasks_shutdown_timeout} seconds, "
            "cancelling them"
        ]

    async def test_start_polling_does_not_wait_for_update_tasks_by_default(
        self, bot: MockedBot, caplog
    ):
        caplog.set_level(logging.INFO, logger="aiogram.dispatcher")
        dispatcher = Dispatcher()
        events: list[str] = []
        started = Event()
        release = Event()

        async def process_update(*_, **__):
            events.append("handler started")
            started.set()
            await release.wait()
            events.append("handler finished")
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            polling = asyncio.create_task(dispatcher.start_polling(bot, handle_signals=False))
            await started.wait()
            await dispatcher.stop_polling()
            assert polling.done()

            assert events == [
                "handler started",
                f"polling stopped {bot.id}",
                "shutdown",
                f"session closed {bot.id}",
            ]
            (handler_task,) = dispatcher._handle_update_tasks
            release.set()
            await handler_task

        assert events[-1] == "handler finished"
        assert "Waiting up to" not in caplog.text

    async def test_start_polling_shutdown_timeout_without_update_tasks(
        self, bot: MockedBot, caplog
    ):
        caplog.set_level(logging.INFO, logger="aiogram.dispatcher")
        dispatcher = Dispatcher()
        events: list[str] = []
        started = Event()

        async def process_update(*_, **__):
            events.append("handler started")
            started.set()
            try:
                await Event().wait()
            except asyncio.CancelledError:
                events.append("handler cancelled")
                raise

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            polling = asyncio.create_task(
                dispatcher.start_polling(
                    bot, handle_signals=False, handle_as_tasks=False, tasks_shutdown_timeout=5
                )
            )
            await started.wait()
            await dispatcher.stop_polling()
            assert polling.done()

        # The handler runs inside the polling task, so it is cancelled together with polling
        assert events == [
            "handler started",
            "handler cancelled",
            "shutdown",
            f"session closed {bot.id}",
        ]
        assert "Waiting up to" not in caplog.text

    async def test_stop_polling_from_handler_does_not_wait_for_itself(
        self, bot: MockedBot, caplog
    ):
        dispatcher = Dispatcher()
        events: list[str] = []
        handler_tasks: list[asyncio.Task[Any]] = []

        async def process_update(*_, **__):
            events.append("handler started")
            handler_task = asyncio.current_task()
            handler_tasks.append(handler_task)
            await dispatcher.stop_polling()
            # The task is tracked again, so it is not garbage collected while it finishes
            assert handler_task in dispatcher._handle_update_tasks
            events.append("handler finished")
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            await asyncio.wait_for(
                dispatcher.start_polling(bot, handle_signals=False, tasks_shutdown_timeout=5),
                timeout=1,
            )
            (handler_task,) = handler_tasks
            await handler_task

        assert events == [
            "handler started",
            f"polling stopped {bot.id}",
            "shutdown",
            f"session closed {bot.id}",
            "handler finished",
        ]
        assert not dispatcher._handle_update_tasks
        assert "were not handled" not in caplog.text

    @pytest.mark.parametrize("stop_started", [False, True])
    async def test_stop_polling_from_handler_is_excluded_only_when_it_starts_the_stop(
        self, stop_started: bool
    ):
        dispatcher = Dispatcher()
        dispatcher._stop_signal = Event()
        dispatcher._stopped_signal = Event()
        tracked_while_waiting: list[bool] = []

        async def stopped_wait() -> bool:
            tracked_while_waiting.append(asyncio.current_task() in dispatcher._handle_update_tasks)
            return True

        async def handler() -> None:
            await dispatcher.stop_polling()

        async with dispatcher._running_lock:
            if stop_started:
                # A signal or another stop_polling() call has already started the stop
                dispatcher._stop_signal.set()
            with patch.object(dispatcher._stopped_signal, "wait", new=stopped_wait):
                handler_task = asyncio.create_task(handler())
                dispatcher._handle_update_tasks.add(handler_task)
                await handler_task

        # The shutdown wait keeps covering the handler unless the handler started the stop
        assert tracked_while_waiting == [stop_started]
        assert handler_task in dispatcher._handle_update_tasks

    async def test_stop_polling_from_handler_after_signal_is_waited_for(
        self, bot: MockedBot, caplog
    ):
        dispatcher = Dispatcher()
        events: list[str] = []

        async def process_update(*_, **__):
            events.append("handler started")
            dispatcher._signal_stop_polling(signal.SIGTERM)
            try:
                await dispatcher.stop_polling()
            except asyncio.CancelledError:
                events.append("handler cancelled")
                raise
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            await asyncio.wait_for(
                dispatcher.start_polling(bot, handle_signals=False, tasks_shutdown_timeout=0.1),
                timeout=1,
            )

        # The stop was started by the signal, so the handler is waited for and then cancelled
        assert events == [
            "handler started",
            f"polling stopped {bot.id}",
            "handler cancelled",
            "shutdown",
            f"session closed {bot.id}",
        ]
        assert "1 update(s) were not handled within 0.1 seconds" in caplog.text
        assert not dispatcher._handle_update_tasks

    async def test_start_polling_waits_for_update_tasks_of_all_bots(self):
        dispatcher = Dispatcher()
        bot1, bot2 = MockedBot(token="42:TEST"), MockedBot(token="43:TEST")
        events: list[str] = []
        both_started = Event()

        async def process_update(*_, bot, **__):
            events.append(f"handler started {bot.id}")
            if len(events) == 2:
                both_started.set()
            await asyncio.sleep(0.05)
            events.append(f"handler finished {bot.id}")
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot1, bot2):
            polling = asyncio.create_task(
                dispatcher.start_polling(
                    bot1, bot2, handle_signals=False, tasks_shutdown_timeout=5
                )
            )
            await both_started.wait()
            await dispatcher.stop_polling()
            assert polling.done()

        assert sorted(events[:2]) == ["handler started 42", "handler started 43"]
        assert sorted(events[2:4]) == ["polling stopped 42", "polling stopped 43"]
        assert sorted(events[4:6]) == ["handler finished 42", "handler finished 43"]
        assert events[6:] == ["shutdown", "session closed 42", "session closed 43"]

    def test_run_polling(self, bot: MockedBot):
        dispatcher = Dispatcher()

        async def stop():
            await asyncio.sleep(0.5)
            await dispatcher.stop_polling()

        start_called = False

        @dispatcher.startup()
        async def startup():
            nonlocal start_called
            start_called = True
            asyncio.create_task(stop())

        original_start_polling = dispatcher.start_polling
        with patch(
            "aiogram.dispatcher.dispatcher.Dispatcher.start_polling",
            side_effect=original_start_polling,
        ) as patched_start_polling:
            dispatcher.run_polling(bot)
            patched_start_polling.assert_awaited_once()

        assert start_called

    def test_run_polling_waits_for_update_tasks(self, bot: MockedBot):
        dispatcher = Dispatcher()
        events: list[str] = []
        stop_tasks: list[asyncio.Task[None]] = []

        async def process_update(*_, **__):
            events.append("handler started")
            # Stop from another task, keeping a reference to it
            stop_tasks.append(asyncio.create_task(dispatcher.stop_polling()))
            await asyncio.sleep(0.1)
            events.append("handler finished")
            return True

        with polling_one_update_per_bot(dispatcher, events, process_update, bot):
            dispatcher.run_polling(bot, handle_signals=False, tasks_shutdown_timeout=5)

        assert events == [
            "handler started",
            f"polling stopped {bot.id}",
            "handler finished",
            "shutdown",
            f"session closed {bot.id}",
        ]

    async def test_feed_webhook_update_fast_process(self, bot: MockedBot):
        dispatcher = Dispatcher()
        dispatcher.message.register(simple_message_handler)

        response = await dispatcher.feed_webhook_update(bot, RAW_UPDATE, _timeout=2)
        assert isinstance(response, TelegramMethod)

    async def test_feed_webhook_update_slow_process(self, bot: MockedBot, recwarn):
        warnings.simplefilter("always")

        dispatcher = Dispatcher()
        dispatcher.message.register(simple_message_handler)

        with patch(
            "aiogram.dispatcher.dispatcher.Dispatcher.silent_call_request",
            new_callable=AsyncMock,
        ) as mocked_silent_call_request:
            response = await dispatcher.feed_webhook_update(bot, RAW_UPDATE, _timeout=0.1)
            assert response is None
            await asyncio.sleep(0.5)
            mocked_silent_call_request.assert_awaited()

    async def test_feed_webhook_update_fast_process_error(self, bot: MockedBot, caplog):
        warnings.simplefilter("always")

        dispatcher = Dispatcher()
        dispatcher.message.register(invalid_message_handler)

        pattern = r"Detected slow response into webhook"
        with pytest.warns(RuntimeWarning, match=pattern) as record:
            response = await dispatcher.feed_webhook_update(bot, RAW_UPDATE, _timeout=0.1)
            assert response is None
            await asyncio.sleep(0.5)

            log_records = [rec.message for rec in caplog.records]
            assert "Cause exception while process update" in log_records[0]

            if not record:
                pytest.fail("Expected 'Detected slow response into webhook' warning.")

    def test_specify_updates_calculation(self):
        def simple_msg_handler() -> None: ...

        def simple_callback_query_handler() -> None: ...

        def simple_poll_handler() -> None: ...

        def simple_edited_msg_handler() -> None: ...

        dispatcher = Dispatcher()
        dispatcher.message.register(simple_msg_handler)

        router1 = Router()
        router1.callback_query.register(simple_callback_query_handler)

        router2 = Router()
        router2.poll.register(simple_poll_handler)

        router21 = Router()
        router21.edited_message.register(simple_edited_msg_handler)

        useful_updates1 = dispatcher.resolve_used_update_types()

        assert sorted(useful_updates1) == sorted(["message"])

        dispatcher.include_router(router1)

        useful_updates2 = dispatcher.resolve_used_update_types()

        assert sorted(useful_updates2) == sorted(["message", "callback_query"])

        dispatcher.include_router(router2)

        useful_updates3 = dispatcher.resolve_used_update_types()

        assert sorted(useful_updates3) == sorted(["message", "callback_query", "poll"])

        router2.include_router(router21)

        useful_updates4 = dispatcher.resolve_used_update_types()

        assert sorted(useful_updates4) == sorted(
            ["message", "callback_query", "poll", "edited_message"]
        )

        useful_updates5 = router2.resolve_used_update_types()

        assert sorted(useful_updates5) == sorted(["poll", "edited_message"])

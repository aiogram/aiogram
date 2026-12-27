import asyncio
import logging
import time
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aiogram import Bot, flags
from aiogram.dispatcher.event.handler import HandlerObject
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.methods import SendChatAction
from aiogram.types import Chat, Message, User
from aiogram.utils.chat_action import ChatActionMiddleware, ChatActionSender
from tests.mocked_bot import MockedBot


class TestChatActionSender:
    async def test_wait(self, bot: Bot):
        sender = ChatActionSender.typing(bot=bot, chat_id=42)
        loop = asyncio.get_running_loop()
        loop.call_soon(sender._close_event.set)
        start = time.monotonic()
        await sender._wait(1)
        assert time.monotonic() - start < 1

    @pytest.mark.parametrize(
        "action",
        [
            "typing",
            "upload_photo",
            "record_video",
            "upload_video",
            "record_voice",
            "upload_voice",
            "upload_document",
            "choose_sticker",
            "find_location",
            "record_video_note",
            "upload_video_note",
        ],
    )
    async def test_factory(self, action: str, bot: MockedBot):
        sender_factory = getattr(ChatActionSender, action)
        sender = sender_factory(chat_id=42, bot=bot)
        assert isinstance(sender, ChatActionSender)
        assert sender.action == action
        assert sender.chat_id == 42
        assert sender.bot is bot
        assert sender.business_connection_id is None

        sender = sender_factory(chat_id=42, bot=bot, business_connection_id="BC1")
        assert sender.action == action
        assert sender.business_connection_id == "BC1"

    async def test_worker(self, bot: Bot):
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                await asyncio.sleep(0.1)
                assert mocked_send_chat_action.await_count > 1
                mocked_send_chat_action.assert_awaited_with(
                    action="typing",
                    chat_id=42,
                    message_thread_id=None,
                    business_connection_id=None,
                )

    async def test_worker_business_connection(self, bot: Bot):
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot,
                chat_id=42,
                interval=0.01,
                initial_sleep=0,
                business_connection_id="BC1",
            ):
                await asyncio.sleep(0.05)
            mocked_send_chat_action.assert_awaited_with(
                action="typing",
                chat_id=42,
                message_thread_id=None,
                business_connection_id="BC1",
            )

    @pytest.mark.parametrize(
        "error_type",
        [TelegramNetworkError, TelegramServerError],
    )
    async def test_worker_retries_after_transient_error(self, error_type, bot: Bot, caplog):
        calls = 0
        second_call = asyncio.Event()

        async def flaky_send_chat_action(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise error_type(
                    method=SendChatAction(chat_id=42, action="typing"),
                    message="temporary failure",
                )
            second_call.set()
            return True

        caplog.set_level(logging.WARNING, logger="aiogram.utils.chat_action")
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=flaky_send_chat_action,
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                async with asyncio.timeout(1):
                    await second_call.wait()

        assert mocked_send_chat_action.await_count >= 2
        assert "temporary failure" in caplog.text
        assert "Retrying in" in caplog.text

    async def test_worker_backs_off_on_repeated_transient_errors(self, bot: Bot):
        calls = 0
        waits = []

        async def failing_send_chat_action(**kwargs):
            nonlocal calls
            calls += 1
            if calls > 3:
                raise TelegramForbiddenError(
                    method=SendChatAction(chat_id=42, action="typing"),
                    message="bot was blocked",
                )
            raise TelegramNetworkError(
                method=SendChatAction(chat_id=42, action="typing"),
                message="temporary failure",
            )

        async def fake_wait(self, interval):
            waits.append(interval)

        with (
            patch.object(ChatActionSender, "_wait", fake_wait),
            patch(
                "aiogram.client.bot.Bot.send_chat_action",
                new_callable=AsyncMock,
                side_effect=failing_send_chat_action,
            ),
        ):
            sender = ChatActionSender.typing(bot=bot, chat_id=42, interval=0.01)
            async with asyncio.timeout(1):
                await sender._worker()

        assert calls == 4
        assert waits == pytest.approx([0, 0.01, 0.02, 0.04])

    async def test_worker_waits_retry_after(self, bot: Bot, caplog):
        timestamps = []
        second_call = asyncio.Event()

        async def flaky_send_chat_action(**kwargs):
            timestamps.append(time.monotonic())
            if len(timestamps) == 1:
                raise TelegramRetryAfter(
                    method=SendChatAction(chat_id=42, action="typing"),
                    message="Too Many Requests",
                    retry_after=1,
                )
            second_call.set()
            return True

        caplog.set_level(logging.WARNING, logger="aiogram.utils.chat_action")
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=flaky_send_chat_action,
        ):
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                async with asyncio.timeout(2):
                    await second_call.wait()

        assert timestamps[1] - timestamps[0] >= 1
        assert "Retrying in 1 seconds" in caplog.text

    async def test_retry_after_does_not_delay_exit(self, bot: Bot):
        first_call = asyncio.Event()

        async def failing_send_chat_action(**kwargs):
            first_call.set()
            raise TelegramRetryAfter(
                method=SendChatAction(chat_id=42, action="typing"),
                message="Too Many Requests",
                retry_after=60,
            )

        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=failing_send_chat_action,
        ):
            sender = ChatActionSender.typing(bot=bot, chat_id=42, interval=0.01)
            await sender._run()
            async with asyncio.timeout(1):
                await first_call.wait()
            start = time.monotonic()
            async with asyncio.timeout(1):
                await sender._stop()

        assert time.monotonic() - start < 1
        assert not sender.running

    @pytest.mark.parametrize(
        "error_type",
        [TelegramForbiddenError, TelegramBadRequest],
    )
    async def test_worker_stops_after_non_retryable_error(self, error_type, bot: Bot, caplog):
        caplog.set_level(logging.WARNING, logger="aiogram.utils.chat_action")
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=error_type(
                method=SendChatAction(chat_id=42, action="typing"),
                message="chat not found",
            ),
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                await asyncio.sleep(0.05)

        assert mocked_send_chat_action.await_count == 1
        assert "chat not found" in caplog.text
        assert "stopping the sender" in caplog.text

    async def test_worker_stops_after_unexpected_error(self, bot: Bot, caplog):
        caplog.set_level(logging.WARNING, logger="aiogram.utils.chat_action")
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=RuntimeError("unexpected boom"),
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                await asyncio.sleep(0.05)

        assert mocked_send_chat_action.await_count == 1
        assert "unexpected boom" in caplog.text

    async def test_worker_does_not_swallow_cancellation(self, bot: Bot):
        with patch(
            "aiogram.client.bot.Bot.send_chat_action",
            new_callable=AsyncMock,
            side_effect=asyncio.CancelledError,
        ) as mocked_send_chat_action:
            async with ChatActionSender.typing(
                bot=bot, chat_id=42, interval=0.01, initial_sleep=0
            ):
                await asyncio.sleep(0.05)

        assert mocked_send_chat_action.await_count == 1

    async def test_stop_retrieves_worker_exception(self, bot: Bot, caplog):
        async def failing_worker():
            raise RuntimeError("worker boom")

        sender = ChatActionSender.typing(bot=bot, chat_id=42)
        sender._task = asyncio.create_task(failing_worker())
        sender._close_event.set()

        caplog.set_level(logging.WARNING, logger="aiogram.utils.chat_action")
        async with asyncio.timeout(1):
            await sender._stop()

        assert sender._task is None
        assert "worker boom" in caplog.text

    async def test_contextmanager(self, bot: MockedBot):
        sender: ChatActionSender = ChatActionSender.typing(bot=bot, chat_id=42)
        assert not sender.running
        await sender._stop()  # nothing

        async with sender:
            assert sender.running
            assert not sender._close_event.is_set()

            with pytest.raises(RuntimeError):
                await sender._run()

        assert not sender.running


class TestChatActionMiddleware:
    @pytest.mark.parametrize(
        "value",
        [
            None,
            "sticker",
            {"action": "upload_photo"},
            {"interval": 1, "initial_sleep": 0.5},
        ],
    )
    async def test_call_default(self, value, bot: Bot):
        async def handler(event, data):
            return "OK"

        if value is None:
            handler1 = flags.chat_action(handler)
        else:
            handler1 = flags.chat_action(value)(handler)

        middleware = ChatActionMiddleware()
        with (
            patch(
                "aiogram.utils.chat_action.ChatActionSender._run",
                new_callable=AsyncMock,
            ) as mocked_run,
            patch(
                "aiogram.utils.chat_action.ChatActionSender._stop",
                new_callable=AsyncMock,
            ) as mocked_stop,
        ):
            data = {"handler": HandlerObject(callback=handler1), "bot": bot}
            message = Message(
                chat=Chat(id=42, type="private", title="Test"),
                from_user=User(id=42, is_bot=False, first_name="Test"),
                date=datetime.now(),
                message_id=42,
            )

            result = await middleware(handler=handler1, event=None, data=data)
            assert result == "OK"
            mocked_run.assert_not_awaited()
            mocked_stop.assert_not_awaited()

            result = await middleware(
                handler=handler1,
                event=message,
                data=data,
            )
            assert result == "OK"
            mocked_run.assert_awaited()
            mocked_stop.assert_awaited()

    @pytest.mark.parametrize("business_connection_id", [None, "BC1"])
    async def test_business_connection_id(self, business_connection_id, bot: Bot):
        async def handler(event, data):
            return "OK"

        message = Message(
            chat=Chat(id=42, type="private", title="Test"),
            from_user=User(id=42, is_bot=False, first_name="Test"),
            date=datetime.now(),
            message_id=42,
            business_connection_id=business_connection_id,
        )
        data = {"handler": HandlerObject(callback=flags.chat_action(handler)), "bot": bot}
        with patch(
            "aiogram.utils.chat_action.ChatActionSender", new_callable=MagicMock
        ) as mocked_sender:
            result = await ChatActionMiddleware()(handler=handler, event=message, data=data)

        assert result == "OK"
        mocked_sender.assert_called_once_with(
            bot=bot,
            chat_id=42,
            action="typing",
            message_thread_id=None,
            business_connection_id=business_connection_id,
        )

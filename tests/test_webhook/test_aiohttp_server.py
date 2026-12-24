import asyncio
import json
import time
from asyncio import Event
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import MultipartReader, web
from aiohttp.test_utils import TestClient
from aiohttp.web_app import Application

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Filter
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import GetMe, Request, SendMessage
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InlineQuery, Message, User
from aiogram.webhook.aiohttp_server import (
    SimpleRequestHandler,
    TokenBasedRequestHandler,
    ip_filter_middleware,
    setup_application,
)
from aiogram.webhook.security import IPFilter
from tests.mocked_bot import MockedBot, bot_full_info


class TestAiohttpServer:
    def test_setup_application(self):
        app = Application()

        dp = Dispatcher()
        setup_application(app, dp)

        assert len(app.router.routes()) == 0
        assert len(app.on_startup) == 2
        assert len(app.on_shutdown) == 1

    async def test_middleware(self, aiohttp_client):
        app = Application()
        ip_filter = IPFilter.default()
        app.middlewares.append(ip_filter_middleware(ip_filter))

        async def handler(request: Request):
            return web.json_response({"ok": True})

        app.router.add_route("POST", "/webhook", handler)
        client: TestClient = await aiohttp_client(app)

        resp = await client.post("/webhook")
        assert resp.status == 401

        resp = await client.post("/webhook", headers={"X-Forwarded-For": "149.154.167.220"})
        assert resp.status == 200

        resp = await client.post(
            "/webhook", headers={"X-Forwarded-For": "149.154.167.220,10.111.0.2"}
        )
        assert resp.status == 200

        resp = await client.post(
            "/webhook", headers={"X-Forwarded-For": " 149.154.167.220 , 10.111.0.2"}
        )
        assert resp.status == 200

        resp = await client.post("/webhook", headers={"X-Forwarded-For": "not-an-ip"})
        assert resp.status == 401

        resp = await client.post("/webhook", headers={"X-Forwarded-For": "::1"})
        assert resp.status == 401

        resp = await client.post("/webhook", headers={"X-Forwarded-For": ","})
        assert resp.status == 401


class TestSimpleRequestHandler:
    async def make_reqest(self, client: TestClient, text: str = "test"):
        return await client.post(
            "/webhook",
            json={
                "update_id": 0,
                "message": {
                    "message_id": 0,
                    "from": {"id": 42, "first_name": "Test", "is_bot": False},
                    "chat": {"id": 42, "is_bot": False, "type": "private"},
                    "date": int(time.time()),
                    "text": text,
                },
            },
        )

    async def test_custom_json_loads_is_used_for_the_update(self, bot: MockedBot, aiohttp_client):
        # The session decoder is optional now, so the handler falls back to
        # json.loads; a custom one must still be honoured.
        app = Application()
        dp = Dispatcher()
        seen: list[str] = []

        def counting_loads(value):
            seen.append(value)
            return json.loads(value)

        bot.session.json_loads = counting_loads

        @dp.message(F.text == "test")
        def handle_message(msg: Message):
            return msg.answer(text="PASS")

        handler = SimpleRequestHandler(dispatcher=dp, bot=bot, handle_in_background=False)
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await self.make_reqest(client=client)

        assert resp.status == 200
        assert len(seen) == 1
        assert "update_id" in seen[0]

    async def test_reply_into_webhook_file(self, bot: MockedBot, aiohttp_client):
        app = Application()
        dp = Dispatcher()

        @dp.message(F.text == "test")
        def handle_message(msg: Message):
            return msg.answer_document(
                caption="PASS",
                document=BufferedInputFile(b"test", filename="test.txt"),
            )

        handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=False,
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await self.make_reqest(client=client)
        assert resp.status == 200
        assert resp.content_type == "multipart/form-data"
        result = {}
        reader = MultipartReader.from_response(resp)
        while part := await reader.next():
            value = await part.read()
            result[part.name] = value.decode()
        assert result["method"] == "sendDocument"
        assert result["caption"] == "PASS"
        assert result["document"].startswith("attach://")
        assert result[result["document"][9:]]

    async def test_reply_into_webhook_text(self, bot: MockedBot, aiohttp_client):
        app = Application()
        dp = Dispatcher()

        @dp.message(F.text == "test")
        def handle_message(msg: Message):
            return msg.answer(text="PASS")

        handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=False,
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await self.make_reqest(client=client)
        assert resp.status == 200
        assert resp.content_type == "application/json"
        result = await resp.json()
        assert result["method"] == "sendMessage"
        assert result["text"] == "PASS"
        assert result["chat_id"] == 42

    async def test_reply_into_webhook_honours_json_dumps(self, bot: MockedBot):
        calls = []

        def dumps(value):
            calls.append(value)
            return json.dumps(value)

        bot.session.json_dumps = dumps
        handler = SimpleRequestHandler(dispatcher=Dispatcher(), bot=bot)
        payload = handler._build_response_writer(
            bot,
            SendMessage(
                chat_id=42, text="x", reply_markup=InlineKeyboardMarkup(inline_keyboard=[])
            ),
        )
        assert payload.content_type == "application/json"
        assert json.loads(payload._value)["reply_markup"] == {"inline_keyboard": []}
        assert calls

    async def test_reply_into_webhook_without_params(self, bot: MockedBot):
        handler = SimpleRequestHandler(dispatcher=Dispatcher(), bot=bot)
        payload = handler._build_response_writer(bot, GetMe())
        assert json.loads(payload._value) == {"method": "getMe"}

    async def test_reply_into_webhook_unhandled(self, bot: MockedBot, aiohttp_client):
        app = Application()
        dp = Dispatcher()

        @dp.message(F.text == "test")
        def handle_message(msg: Message):
            return msg.answer(text="PASS")

        handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=False,
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await self.make_reqest(client=client, text="spam")
        assert resp.status == 200
        assert resp.content_type == "application/json"
        expected_result = {}
        assert await resp.json() == expected_result

    async def test_reply_into_webhook_background(self, bot: MockedBot, aiohttp_client):
        app = Application()
        dp = Dispatcher()

        handler_event = Event()

        @dp.message(F.text == "test")
        def handle_message(msg: Message):
            handler_event.set()
            return msg.answer(text="PASS")

        handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=True,
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        with patch(
            "aiogram.dispatcher.dispatcher.Dispatcher.silent_call_request",
            new_callable=AsyncMock,
        ) as mocked_silent_call_request:
            method_called_event = asyncio.Event()
            mocked_silent_call_request.side_effect = lambda *args, **kwargs: (
                method_called_event.set()
            )

            handler_event.clear()
            resp = await self.make_reqest(client=client)
            assert resp.status == 200
            await asyncio.wait_for(handler_event.wait(), timeout=3)
            await asyncio.wait_for(method_called_event.wait(), timeout=3)
            # Python 3.12 had some changes to asyncio which make it quite a bit faster. But
            # probably because of that the assert_awaited call is consistently scheduled before the
            # silent_call_request call - failing the test. So we wait for the method to be called
            # before asserting if it has been awaited.
            mocked_silent_call_request.assert_awaited()
        result = await resp.json()
        assert not result

    @pytest.mark.parametrize("handle_in_background", [True, False])
    async def test_invalid_update_is_answered_with_200(
        self, bot: MockedBot, aiohttp_client, caplog, handle_in_background: bool
    ):
        app = Application()
        dp = Dispatcher()
        handled = Event()

        @dp.message(F.text == "test")
        async def handle_message(msg: Message):
            handled.set()

        handler = SimpleRequestHandler(
            dispatcher=dp, bot=bot, handle_in_background=handle_in_background
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await client.post(
            "/webhook",
            json={
                "update_id": 1,
                "message": {
                    "message_id": 1,
                    "date": 1,
                    "chat": {"id": 42, "type": "private"},
                    "photo": [{}] * 100,
                },
            },
        )
        assert resp.status == 200
        assert await resp.json() == {}
        tasks = list(handler._background_feed_update_tasks)
        await asyncio.gather(*tasks)  # re-raises if a background task failed
        assert not handled.is_set()
        [record] = [r for r in caplog.records if r.name == "aiogram.webhook"]
        assert "Update id=1 is skipped" in record.getMessage()

        # The next valid update is handled as usual
        resp = await self.make_reqest(client=client)
        assert resp.status == 200
        await asyncio.wait_for(handled.wait(), timeout=3)

    @pytest.mark.parametrize("handle_in_background", [True, False])
    @pytest.mark.parametrize("charset", ["utf-16", "punycode"])
    async def test_request_charset_is_ignored(
        self, bot: MockedBot, aiohttp_client, handle_in_background: bool, charset: str
    ):
        app = Application()
        dp = Dispatcher()
        handled = Event()

        @dp.message(F.text == "é")
        async def handle_message(msg: Message):
            handled.set()

        handler = SimpleRequestHandler(
            dispatcher=dp, bot=bot, handle_in_background=handle_in_background
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        update = {
            "update_id": 1,
            "message": {"message_id": 1, "date": 1, "chat": {"id": 42, "type": "private"}},
        }
        update["message"]["text"] = "é"
        resp = await client.post(
            "/webhook",
            data=json.dumps(update, ensure_ascii=False).encode(),
            headers={"Content-Type": f"application/json; charset={charset}"},
        )
        assert resp.status == 200
        await asyncio.wait_for(handled.wait(), timeout=3)

    async def test_verify_secret(self, bot: MockedBot, aiohttp_client):
        app = Application()
        dp = Dispatcher()
        handler = SimpleRequestHandler(
            dispatcher=dp, bot=bot, handle_in_background=False, secret_token="vasya228"
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)
        resp = await self.make_reqest(client=client)
        assert resp.status == 401

    @pytest.mark.parametrize("handle_in_background", [True, False])
    async def test_filter_requiring_dispatcher(
        self, bot: MockedBot, aiohttp_client, handle_in_background: bool
    ):
        """Regression: webhook-fed updates must expose `dispatcher` to filters/handlers
        the same way polling does (FSM-state filter shape from the original report)."""
        app = Application()
        dp = Dispatcher()
        handled = Event()

        class StateFilter(Filter):
            async def __call__(self, query: InlineQuery, bot: Bot, dispatcher: Dispatcher) -> bool:
                key = StorageKey(bot_id=bot.id, chat_id=42, user_id=42)
                return await dispatcher.storage.get_state(key) == "playing"

        @dp.inline_query(StateFilter())
        async def handle_inline_query(query: InlineQuery):
            handled.set()

        await dp.storage.set_state(StorageKey(bot_id=bot.id, chat_id=42, user_id=42), "playing")

        handler = SimpleRequestHandler(
            dispatcher=dp, bot=bot, handle_in_background=handle_in_background
        )
        handler.register(app, path="/webhook")
        client: TestClient = await aiohttp_client(app)

        resp = await client.post(
            "/webhook",
            json={
                "update_id": 1,
                "inline_query": {
                    "id": "query",
                    "from": {"id": 42, "first_name": "Test", "is_bot": False},
                    "query": "42:: ",
                    "offset": "",
                },
            },
        )
        assert resp.status == 200
        await asyncio.wait_for(handled.wait(), timeout=3)


class TestTokenBasedRequestHandler:
    async def test_verify_secret(self, bot: MockedBot):
        dispatcher = Dispatcher()
        handler = TokenBasedRequestHandler(dispatcher=dispatcher)
        assert handler.verify_secret("petro328", bot)

    async def test_register(self):
        dispatcher = Dispatcher()
        app = Application()

        handler = TokenBasedRequestHandler(dispatcher=dispatcher)

        assert len(app.router.routes()) == 0
        with pytest.raises(ValueError):
            handler.register(app, path="/webhook")

        assert len(app.router.routes()) == 0
        handler.register(app, path="/webhook/{bot_token}")
        assert len(app.router.routes()) == 1

    async def test_close(self):
        dispatcher = Dispatcher()

        handler = TokenBasedRequestHandler(dispatcher=dispatcher)

        bot1 = handler.bots["42:TEST"] = MockedBot(token="42:TEST")
        bot1.add_result_for(GetMe, ok=True, result=bot_full_info())
        assert await bot1.get_me()
        assert not bot1.session.closed
        bot2 = handler.bots["1337:TEST"] = MockedBot(token="1337:TEST")
        bot2.add_result_for(GetMe, ok=True, result=bot_full_info(id=1337))
        assert await bot2.get_me()
        assert not bot2.session.closed

        await handler.close()
        assert bot1.session.closed
        assert bot2.session.closed

    async def test_resolve_bot(self):
        dispatcher = Dispatcher()
        handler = TokenBasedRequestHandler(dispatcher=dispatcher)

        @dataclass
        class FakeRequest:
            match_info: dict[str, Any]

        bot1 = await handler.resolve_bot(request=FakeRequest(match_info={"bot_token": "42:TEST"}))
        assert bot1.id == 42

        bot2 = await handler.resolve_bot(
            request=FakeRequest(match_info={"bot_token": "1337:TEST"})
        )
        assert bot2.id == 1337

        bot3 = await handler.resolve_bot(
            request=FakeRequest(match_info={"bot_token": "1337:TEST"})
        )
        assert bot3.id == 1337

        assert bot2 == bot3
        assert len(handler.bots) == 2

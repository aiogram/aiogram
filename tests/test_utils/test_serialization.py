from datetime import datetime

import pytest
from pydantic_core import PydanticSerializationError

from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, MessageEntityType, ParseMode
from aiogram.methods import SendMessage
from aiogram.types import Chat, LinkPreviewOptions, Message, MessageEntity, User
from aiogram.utils.serialization import (
    DeserializedTelegramObject,
    deserialize_telegram_object,
    deserialize_telegram_object_to_python,
)


class TestSerialize:
    def test_deserialize(self):
        method = SendMessage(chat_id=42, text="<b>test</b>", parse_mode="HTML")
        deserialized = deserialize_telegram_object(method)
        assert isinstance(deserialized, DeserializedTelegramObject)
        assert isinstance(deserialized.data, dict)
        assert deserialized.data["chat_id"] == 42

    def test_deserialize_default(self):
        message = Message(
            message_id=42,
            date=datetime.now(),
            chat=Chat(id=42, type=ChatType.PRIVATE, first_name="Test"),
            from_user=User(id=42, first_name="Test", is_bot=False),
            text="https://example.com",
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            entities=[MessageEntity(type=MessageEntityType.URL, length=19, offset=0)],
        )
        with pytest.raises(PydanticSerializationError):
            # https://github.com/aiogram/aiogram/issues/1450
            message.model_dump_json(exclude_none=True)

        deserialized = deserialize_telegram_object(message)
        assert deserialized.data["link_preview_options"] == {"is_disabled": True}
        assert isinstance(deserialized.data["date"], int)

    def test_deserialize_with_custom_default(self):
        default = DefaultBotProperties(parse_mode="HTML")
        method = SendMessage(chat_id=42, text="<b>test</b>")

        deserialized = deserialize_telegram_object(method, default=default)
        assert deserialized.data["parse_mode"] == ParseMode.HTML
        assert deserialized.data["parse_mode"] != method.parse_mode

    def test_deserialize_telegram_object_to_python(self):
        method = SendMessage(chat_id=42, text="<b>test</b>", parse_mode="HTML")
        deserialized = deserialize_telegram_object_to_python(method)
        assert isinstance(deserialized, dict)


class TestFakeSession:
    @pytest.mark.parametrize(
        "default",
        [
            None,
            DefaultBotProperties(parse_mode="HTML"),
            DefaultBotProperties(link_preview_is_disabled=True),
            DefaultBotProperties(protect_content=True),
        ],
    )
    def test_defaults_resolved(self, default):
        from aiogram.client.default import Default

        method = SendMessage(
            chat_id=42,
            text="x",
            parse_mode=Default("parse_mode"),
            link_preview_options=Default("link_preview"),
            protect_content=Default("protect_content"),
        )
        props = default or DefaultBotProperties()
        data = deserialize_telegram_object(method, default=default).data
        assert data.get("parse_mode") == props.parse_mode
        assert data.get("protect_content") == props.protect_content
        assert ("link_preview_options" in data) == bool(props.link_preview_is_disabled)

    def test_files_collected(self):
        from aiogram.types import BufferedInputFile

        file = BufferedInputFile(b"x", filename="a.txt")
        result = deserialize_telegram_object({"document": file})
        assert list(result.files.values()) == [file]
        assert result.data["document"] == f"attach://{next(iter(result.files))}"

    def test_no_client_session_and_threads(self, monkeypatch):
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        import aiohttp

        def boom(*args, **kwargs):
            raise AssertionError("ClientSession created")

        monkeypatch.setattr(aiohttp.ClientSession, "__init__", boom)

        def run():
            async def inner():
                return deserialize_telegram_object(SendMessage(chat_id=1, text="t")).data

            return asyncio.run(inner())

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: run(), range(2)))
        assert results[0] == results[1] == {"chat_id": 1, "text": "t", "method": "sendMessage"}

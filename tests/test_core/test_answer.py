"""B-09: `Message.answer`, the shortcut that builds a `SendMessage` and calls the bot."""

import json
from pathlib import Path

import pytest
from benchmarks.adapters.aiogram3 import fake_api
from benchmarks.adapters.aiogram4 import SpikeBot

from aiogram import _core
from aiogram.types import BufferedInputFile

WIRE = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
UPDATE = json.loads((WIRE / "update.text.small.json").read_bytes())
RESPONSE = (WIRE / "response.sendMessage.json").read_bytes()
SendMessage = _core.methods.SendMessage
decode_update = _core.decode.decode_update
views = _core.views


class RecordingBot:
    def __init__(self):
        self.methods = []

    def __call__(self, method):
        self.methods.append(method)
        return "sentinel"


def message(bot, **fields):
    update = json.loads(json.dumps(UPDATE))
    update["message"].update(fields)
    return decode_update(json.dumps(update).encode(), bot).message


def test_answer_builds_send_message():
    bot = RecordingBot()
    m = message(bot)
    markup = views.InlineKeyboardMarkup(inline_keyboard=[[{"text": "a", "callback_data": "b"}]])
    assert m.answer(text="yo", parse_mode=None, reply_markup=markup) == "sentinel"
    (method,) = bot.methods
    assert isinstance(method, SendMessage)
    assert method.chat_id == m.chat.id
    assert method.text == "yo"
    assert method.parse_mode is None
    assert method.reply_markup == markup
    assert method.message_thread_id is None
    assert method.business_connection_id is None
    assert method.direct_messages_topic_id is None


@pytest.mark.parametrize(
    ("fields", "attr", "expected"),
    [
        ({"message_thread_id": 9, "is_topic_message": True}, "message_thread_id", 9),
        ({"message_thread_id": 9, "is_topic_message": False}, "message_thread_id", None),
        ({"message_thread_id": 9}, "message_thread_id", None),
        ({"business_connection_id": "bc"}, "business_connection_id", "bc"),
        ({"direct_messages_topic": {"topic_id": 7}}, "direct_messages_topic_id", 7),
    ],
)
def test_answer_fills_from_message(fields, attr, expected):
    bot = RecordingBot()
    message(bot, **fields).answer(text="yo")
    assert getattr(bot.methods[0], attr) == expected


@pytest.mark.parametrize(
    "name", ["chat_id", "message_thread_id", "business_connection_id", "direct_messages_topic_id"]
)
def test_answer_rejects_filled_names(name):
    bot = RecordingBot()
    with pytest.raises(TypeError, match=name):
        message(bot).answer(text="yo", **{name: 1})
    assert not bot.methods


def test_answer_is_keyword_only_and_needs_a_bot():
    bot = RecordingBot()
    with pytest.raises(TypeError):
        message(bot).answer("yo")
    with pytest.raises(TypeError, match="text"):
        message(bot).answer()
    with pytest.raises(RuntimeError, match="not bound"):
        decode_update(json.dumps(UPDATE).encode()).message.answer(text="yo")


async def test_answer_end_to_end():
    base_url, close = await fake_api({"sendMessage": RESPONSE})
    bot = SpikeBot(base_url)
    try:
        coro = message(bot).answer(text="yo")
        assert hasattr(coro, "send")
        sent = await coro
        assert isinstance(sent, views.Message)
        assert sent.bot is bot
        assert sent.text == "hello"
    finally:
        await bot.close()
        await close()


async def test_multipart_end_to_end():
    base_url, close = await fake_api({"sendMessage": RESPONSE})
    bot = SpikeBot(base_url)
    try:
        method = SendMessage(
            chat_id=1,
            text="yo",
            suggested_post_parameters={"f": BufferedInputFile(b"data", "a.txt")},
        )
        sent = await bot(method)
        assert sent.bot is bot
        assert sent.message_id == json.loads(RESPONSE)["result"]["message_id"]
    finally:
        await bot.close()
        await close()

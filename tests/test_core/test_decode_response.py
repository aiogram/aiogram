"""B-09: `decode_response` (the response path of a method)."""

import json
from pathlib import Path

import pytest

from aiogram import _core

WIRE = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
SendMessage = _core.methods.SendMessage
decode_response = _core.decode.decode_response
ApiErrorResponse = _core.decode.ApiErrorResponse
ResponseDecodeError = _core.decode.ResponseDecodeError
views = _core.views


class Bot:
    pass


def fixture(name: str) -> bytes:
    return (WIRE / f"{name}.json").read_bytes()


def test_decodes_a_message_bound_to_the_bot():
    raw = fixture("response.sendMessage")
    bot = Bot()
    message = decode_response(SendMessage, raw, bot)
    result = json.loads(raw)["result"]
    assert isinstance(message, views.Message)
    assert message.bot is bot
    assert message.message_id == result["message_id"]
    assert message.chat.id == result["chat"]["id"]
    assert message.text == result["text"]
    assert json.loads(message.raw_json) == result
    assert decode_response(SendMessage, raw).bot is None


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("response.error.400", (400, "Bad Request: message text is empty", None)),
        ("response.error.429", (429, "Too Many Requests: retry after 5", {"retry_after": 5})),
    ],
)
def test_error_envelope(name, args):
    with pytest.raises(ApiErrorResponse) as info:
        decode_response(SendMessage, fixture(name), Bot())
    assert info.value.args == args
    assert (info.value.error_code, info.value.description, info.value.parameters) == args


@pytest.mark.parametrize("raw", [b'{"ok":true,"result":{"x":1}}', b"not json", b'{"result":{}}'])
def test_broken_body(raw):
    with pytest.raises(ResponseDecodeError) as info:
        decode_response(SendMessage, raw, Bot())
    assert isinstance(info.value, ValueError)
    assert info.value.raw == raw


@pytest.mark.parametrize("method", [_core.methods._ValueProbe, int])
def test_other_method_class(method):
    with pytest.raises(TypeError):
        decode_response(method, fixture("response.sendMessage"), Bot())


def test_large_body_decodes():
    envelope = json.loads(fixture("response.sendMessage"))
    envelope["result"]["text"] = "x" * (1 << 20)
    raw = json.dumps(envelope).encode()
    assert len(raw) >= 1 << 20
    message = decode_response(SendMessage, raw, Bot())
    assert message.text == envelope["result"]["text"]
    assert json.loads(message.raw_json) == envelope["result"]

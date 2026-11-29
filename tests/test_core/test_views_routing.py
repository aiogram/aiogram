"""B-05: `Update.routing_keys()` against the 3.x behaviour it replaces (13 B14, 03 §3)."""

import json
import sys
import unicodedata
from pathlib import Path

import pytest

from aiogram import _core
from aiogram import types as v3
from aiogram.filters import Command
from aiogram.filters.command import CommandException

decode_update = _core.decode.decode_update

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

# every code point Python's `str.split()` splits on, plus every other separator / control / format
# character: Rust's rule is the Unicode `White_Space` property, which only those categories hold
SPACES = [chr(c) for c in range(sys.maxunicode + 1) if chr(c).isspace()]
OTHERS = [
    chr(c)
    for c in range(sys.maxunicode + 1)
    if unicodedata.category(chr(c)) in {"Zs", "Zl", "Zp", "Cc", "Cf"} and not chr(c).isspace()
]
assert "\x1c" in SPACES and "\xa0" in SPACES and "᠎" in OTHERS and "﻿" in OTHERS


def texts():
    yield from ["", " ", "\t\n", "/", "/start", "/start ", " /start", "/start@", "/start@bot"]
    yield from ["/start@bot  arg  ", "/start arg1 arg2", "/a@b@c d", "@x", "hello world"]
    yield from ["😀cmd", "/cm😀d@b😀t a😀", "/start\U0001f600args", "/\U0001f600", "x" * 4096]
    for ch in SPACES + OTHERS:
        yield f"/cmd{ch}arg{ch}{ch}more{ch}"
        yield f"{ch}{ch}/cmd@bot{ch}"


def expected(text: str):
    try:
        c = Command.extract_command(text)
    except CommandException:
        return None
    return (c.prefix, c.command, c.mention, c.args)


def update(**message) -> bytes:
    body = {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}, **message}
    return json.dumps({"update_id": 1, "message": body}).encode()


def test_command_parity_matrix():
    cases = list(texts())
    assert len(cases) > 500
    mismatches = [
        (text, keys.command, expected(text))
        for text in cases
        if (keys := decode_update(update(text=text)).routing_keys()).command != expected(text)
    ]
    assert mismatches == []


@pytest.mark.parametrize(
    ("message", "text"),
    [
        ({"text": "/a"}, "/a"),
        ({"caption": "/b"}, "/b"),
        ({"text": "", "caption": "/c"}, "/c"),
        ({"text": "/d", "caption": "/e"}, "/d"),
        ({}, None),
    ],
)
def test_text_is_text_or_caption(message, text):
    keys = decode_update(update(**message)).routing_keys()
    assert keys.text == text
    if text is None:
        assert keys.command is None
    else:
        assert keys.command == expected(text)


CONTENT = [
    {"text": "hi"},
    {"text": "", "photo": [{"file_id": "a", "file_unique_id": "b", "width": 1, "height": 1}]},
    {"photo": []},
    {"text": "hi", "photo": [{"file_id": "a", "file_unique_id": "b", "width": 1, "height": 1}]},
    {"new_chat_members": [{"id": 1, "is_bot": False, "first_name": "A"}]},
    {"new_chat_members": []},
    {"left_chat_member": {"id": 1, "is_bot": False, "first_name": "A"}},
    {"new_chat_title": "t"},
    {"new_chat_title": ""},
    {"new_chat_photo": []},
    {"delete_chat_photo": True},
    {"delete_chat_photo": False},
    {"group_chat_created": True},
    {"supergroup_chat_created": True},
    {"channel_chat_created": True},
    {"migrate_to_chat_id": -100},
    {"migrate_from_chat_id": -100},
    {"migrate_from_chat_id": 0},
    {"connected_website": "example.com"},
    {"pinned_message": {"chat": {"id": 1, "type": "private"}, "message_id": 2, "date": 0}},
    {"dice": {"emoji": "🎲", "value": 3}},
    {
        "poll": {
            "id": "p",
            "question": "q",
            "options": [],
            "total_voter_count": 0,
            "is_closed": False,
            "is_anonymous": True,
            "type": "regular",
            "allows_multiple_answers": False,
            "allows_revoting": False,
            "members_only": False,
        }
    },
    {"location": {"latitude": 1.0, "longitude": 2.0}},
    {"contact": {"phone_number": "1", "first_name": "A"}},
    {"forum_topic_closed": {}},
    {"forum_topic_closed": {}, "location": {"latitude": 1.0, "longitude": 2.0}},
    {
        "sticker": {
            "file_id": "a",
            "file_unique_id": "b",
            "type": "regular",
            "width": 1,
            "height": 1,
            "is_animated": False,
            "is_video": False,
        }
    },
    {"video_chat_ended": {"duration": 5}},
    {},
]


@pytest.mark.parametrize("message", CONTENT)
def test_content_kind_matches_3x(message):
    raw = update(**message)
    want = v3.Update.model_validate_json(raw).message.content_type
    assert decode_update(raw).routing_keys().content_kind == want


@pytest.mark.parametrize(
    "name", ["update.realistic", "update.text.small", "update.media.large", "update.callback"]
)
def test_corpus_keys_match_3x(name):
    raw = (CORPUS / f"{name}.json").read_bytes()
    want = v3.Update.model_validate_json(raw)
    keys = decode_update(raw).routing_keys()
    assert keys.event_type == want.event_type
    if want.message is not None:
        text = want.message.text or want.message.caption
        assert keys.text == text
        assert keys.command == (expected(text) if text else None)
        assert keys.chat_type == want.message.chat.type
        assert keys.content_kind == want.message.content_type
        assert keys.callback_data is None
    if want.callback_query is not None:
        assert keys.callback_data == want.callback_query.data
        assert keys.chat_type == want.callback_query.message.chat.type
        assert (keys.text, keys.command, keys.content_kind) == (None, None, None)


@pytest.mark.parametrize("event", ["message", "edited_message", "channel_post"])
def test_message_events(event):
    body = {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "channel"}, "text": "/x y"}
    keys = decode_update(json.dumps({"update_id": 1, event: body}).encode()).routing_keys()
    assert keys.event_type == event
    assert keys.command == ("/", "x", None, "y")
    assert keys.chat_type == "channel"
    assert keys.content_kind == "text"


def test_callback_query_keys():
    query = {
        "id": "q",
        "from": {"id": 1, "is_bot": False, "first_name": "A"},
        "chat_instance": "c",
    }
    keys = decode_update(
        json.dumps({"update_id": 1, "callback_query": query}).encode()
    ).routing_keys()
    assert (keys.event_type, keys.callback_data, keys.chat_type) == ("callback_query", None, None)
    query["message"] = {"chat": {"id": 1, "type": "group"}, "message_id": 2, "date": 0}
    query["data"] = "d"
    keys = decode_update(
        json.dumps({"update_id": 1, "callback_query": query}).encode()
    ).routing_keys()
    assert (keys.callback_data, keys.chat_type) == ("d", "group")
    query["message"] = {"date": 5}  # a malformed member: `Unknown…`, no chat
    keys = decode_update(
        json.dumps({"update_id": 1, "callback_query": query}).encode()
    ).routing_keys()
    assert keys.chat_type is None


def test_other_and_unknown_events():
    poll = {"update_id": 1, "poll": {"id": "p"}}
    keys = decode_update(json.dumps(poll).encode()).routing_keys()
    assert keys.event_type == "poll"
    assert (keys.text, keys.command, keys.chat_type, keys.content_kind) == (None,) * 4
    unknown = decode_update((CORPUS / "update.unknown-type.json").read_bytes()).routing_keys()
    assert unknown.event_type == next(
        iter(json.loads((CORPUS / "update.unknown-type.json").read_bytes()).keys() - {"update_id"})
    )
    assert decode_update(b'{"update_id": 1}').routing_keys().event_type is None


def test_unknown_event_key_is_json_decoded():
    raw = b'{"update_id": 1, "future\\u005fevent": {}, "x\\u00e9": 1}'
    assert decode_update(raw).routing_keys().event_type == "future_event"


def test_keys_are_cached_and_frozen():
    u = decode_update(update(text="/start"))
    keys = u.routing_keys()
    assert u.routing_keys() is keys
    with pytest.raises(AttributeError):
        keys.text = "x"  # type: ignore[misc]

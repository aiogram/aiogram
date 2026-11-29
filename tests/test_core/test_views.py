"""B-05: the Python views over the decoded spike tree (`aiogram._core.views` / `.decode`)."""

import ctypes
import gc
import json
import threading
import types
import warnings
import weakref
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aiogram import _core
from aiogram import types as v3
from aiogram.client.default import Default

views = _core.views
UpdateDecodeError = _core.decode.UpdateDecodeError
decode_update = _core.decode.decode_update
decode_updates_response = _core.decode.decode_updates_response

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)


def wire(name: str) -> bytes:
    return (CORPUS / f"{name}.json").read_bytes()


def user(n: int, **extra):
    return {"id": n, "is_bot": False, "first_name": f"First{n}", **extra}


def chat(n: int, kind: str = "supergroup", **extra):
    return {"id": -n, "type": kind, **extra}


def entity(kind: str = "bold", **extra):
    return {"type": kind, "offset": 0, "length": 4, **extra}


def photo(n: int):
    return {
        "file_id": f"f{n}",
        "file_unique_id": f"u{n}",
        "width": 90,
        "height": 60,
        "file_size": n,
    }


BUTTON = {
    "text": "all",
    "icon_custom_emoji_id": "e1",
    "style": "primary",
    "url": "https://example.com",
    "callback_data": "cb",
    "switch_inline_query": "q",
    "switch_inline_query_current_chat": "qc",
    "pay": True,
}
ENTITY = entity(
    "text_mention",
    url="https://example.com/e",
    user=user(9, last_name="L", username="u9", language_code="uk", is_premium=True),
    language="python",
    custom_emoji_id="ce",
    unix_time=1700000000,
    date_time_format="r",
)


def message(n: int, **extra):
    return {"message_id": n, "date": 1700000000 + n, "chat": chat(n), **extra}


# every field the spike decodes on `Message` and its children, set at least once
KITCHEN_SINK = message(
    1,
    message_thread_id=7,
    **{"from": user(1, last_name="Last", username="first1", language_code="en")},
    sender_chat=chat(2, "channel", title="T", username="ch"),
    sender_boost_count=3,
    sender_business_bot=user(3, is_bot=True),
    sender_tag="tag",
    guest_query_id="gq",
    business_connection_id="bc",
    forward_origin={"type": "user", "date": 1700000001, "sender_user": user(4)},
    is_topic_message=True,
    is_automatic_forward=False,
    reply_to_message=message(
        2, forward_origin={"type": "hidden_user", "date": 1700000002, "sender_user_name": "H"}
    ),
    quote={"text": "quoted", "position": 2, "entities": [entity()], "is_manual": True},
    reply_to_checklist_task_id=5,
    reply_to_poll_option_id="po",
    via_bot=user(5, is_bot=True),
    guest_bot_caller_user=user(6),
    guest_bot_caller_chat=chat(6, "private", first_name="F", last_name="L"),
    edit_date=1700000100,
    has_protected_content=True,
    is_from_offline=True,
    is_paid_post=False,
    media_group_id="mg",
    author_signature="sig",
    paid_star_count=10,
    text="/start@bot args",
    entities=[ENTITY, entity("bot_command")],
    link_preview_options={
        "is_disabled": False,
        "url": "https://example.com/p",
        "prefer_small_media": True,
        "prefer_large_media": False,
        "show_above_text": True,
    },
    effect_id="fx",
    photo=[photo(1), photo(2)],
    caption="cap",
    caption_entities=[entity("italic")],
    show_caption_above_media=True,
    has_media_spoiler=False,
    new_chat_members=[user(7), user(8)],
    left_chat_member=user(10),
    new_chat_title="title",
    new_chat_photo=[photo(3)],
    delete_chat_photo=True,
    group_chat_created=True,
    supergroup_chat_created=True,
    channel_chat_created=True,
    migrate_to_chat_id=-100,
    migrate_from_chat_id=-200,
    pinned_message=message(
        3,
        forward_origin={
            "type": "chat",
            "date": 1700000003,
            "sender_chat": chat(3),
            "author_signature": "a",
        },
    ),
    connected_website="example.com",
    reply_markup={"inline_keyboard": [[BUTTON, {"text": "b"}], [{"text": "c"}]]},
    receiver_user=user(11),
    ephemeral_message_id=12,
)
CHANNEL_POST = message(
    4,
    forward_origin={
        "type": "channel",
        "date": 1700000004,
        "chat": chat(4, "channel"),
        "message_id": 40,
        "author_signature": "s",
    },
    pinned_message={"chat": chat(5), "message_id": 50, "date": 0},
)
CALLBACK = {
    "id": "q1",
    "from": user(12),
    "chat_instance": "ci",
    "message": message(6, text="hi"),
    "inline_message_id": "im",
    "data": "payload",
    "game_short_name": "g",
}
SYNTHETIC = {
    "kitchen-sink": {"update_id": 1, "message": KITCHEN_SINK},
    "edited": {"update_id": 2, "edited_message": message(5, text="edit")},
    "channel-post": {"update_id": 3, "channel_post": CHANNEL_POST},
    "callback": {"update_id": 4, "callback_query": CALLBACK},
    "callback-inaccessible": {
        "update_id": 5,
        "callback_query": {**CALLBACK, "message": {"chat": chat(7), "message_id": 7, "date": 0}},
    },
}
FIXTURES = [
    "update.realistic",
    "update.text.small",
    "update.callback",
    "update.media.large",
    "update.message.wide-sparse",
]


def inputs():
    for name in FIXTURES:
        yield pytest.param(wire(name), id=name)
    for name, data in SYNTHETIC.items():
        yield pytest.param(json.dumps(data).encode(), id=name)


def getters(cls) -> list[str]:
    return sorted(
        name
        for name, attr in vars(cls).items()
        if isinstance(attr, types.GetSetDescriptorType) and name not in {"raw", "raw_json"}
    )


def same(got, want, path: str) -> None:
    """`got` (native) reads as `want` (3.x pydantic) does, through every getter."""
    if isinstance(want, Default):
        want = None  # 3.x keeps its request-side default sentinel on an absent field
    if want is None or isinstance(want, (bool, int, str, datetime)):
        assert got == want, path
        assert type(got) is (str if isinstance(want, str) else type(want)), path
    elif isinstance(want, list):
        assert isinstance(got, tuple), path
        assert len(got) == len(want), path
        for i, (g, w) in enumerate(zip(got, want, strict=True)):
            same(g, w, f"{path}[{i}]")
    else:
        assert type(got).__name__ == type(want).__name__, path
        for name in getters(type(got)):
            if name == "decode_error":
                continue
            try:
                value = getattr(got, name)
            except NotImplementedError:
                continue
            same(value, getattr(want, name), f"{path}.{name}")
            # a second read is the cached one
            assert getattr(got, name) == value, path


@pytest.mark.parametrize("raw", inputs())
def test_views_read_as_3x(raw: bytes):
    same(decode_update(raw), v3.Update.model_validate_json(raw), "update")


def test_every_decoded_field_is_set_in_the_synthetic_inputs():
    # the kitchen sink sets every field the spike decodes (so every getter arm runs)
    message = decode_update(json.dumps(SYNTHETIC["kitchen-sink"]).encode()).message
    for name in getters(views.Message):
        try:
            value = getattr(message, name)
        except NotImplementedError:
            continue
        assert value is not None, name


def test_module_and_names():
    update = decode_update(wire("update.realistic"))
    assert type(update).__module__ == "aiogram.types"
    assert type(update.message).__qualname__ == "Message"
    assert type(update.message).__module__ == "aiogram.types"
    assert UpdateDecodeError.__module__ == "aiogram.exceptions"
    assert issubclass(UpdateDecodeError, ValueError)
    # no `__dict__` / `__weakref__` slots (08 §7 item 6)
    for obj in (update, update.message, update.message.from_user):
        assert not hasattr(obj, "__dict__")
        with pytest.raises(TypeError):
            weakref.ref(obj)


def test_identity_within_a_view():
    update = decode_update(wire("update.realistic"))
    message = update.message
    assert update.message is message
    assert message.chat is message.chat
    assert message.from_user is message.from_user
    assert message.caption is message.caption
    assert message.date is message.date
    assert message.entities is message.entities
    assert message.caption_entities is message.caption_entities
    assert message.caption_entities[0] is message.caption_entities[0]
    assert message.reply_markup.inline_keyboard is message.reply_markup.inline_keyboard
    # a new view has its own cache
    assert decode_update(wire("update.realistic")).message is not message


def test_collections_are_tuples():
    message = decode_update(json.dumps(SYNTHETIC["kitchen-sink"]).encode()).message
    assert isinstance(message.photo, tuple)
    assert isinstance(message.entities, tuple)
    assert isinstance(message.new_chat_members, tuple)
    rows = message.reply_markup.inline_keyboard
    assert isinstance(rows, tuple)
    assert all(isinstance(row, tuple) for row in rows)
    assert [[b.text for b in row] for row in rows] == [["all", "b"], ["c"]]


def test_scalars_and_conversions():
    message = decode_update(json.dumps(SYNTHETIC["kitchen-sink"]).encode()).message
    assert message.date == datetime(2023, 11, 14, 22, 13, 21, tzinfo=UTC)
    assert message.date.utcoffset().total_seconds() == 0
    assert message.edit_date == 1700000100  # an int, as in 3.x
    assert message.chat.type == "supergroup"
    # enum strings are interned, unknown ones are plain strings
    assert (
        message.entities[0].type
        is decode_update(json.dumps(SYNTHETIC["kitchen-sink"]).encode()).message.entities[0].type
    )
    assert (
        message.from_user.language_code
        is decode_update(wire("update.text.small")).message.from_user.language_code
    )


def test_unknown_enum_values_and_strings():
    data = message(1, chat=chat(1, "brand_new"), text="x", entities=[entity("sparkle")])
    data["from"] = user(1, language_code="xx-new")
    m = decode_update(json.dumps({"update_id": 1, "message": data}).encode()).message
    assert m.chat.type == "brand_new"
    assert m.entities[0].type == "sparkle"
    assert m.from_user.language_code == "xx-new"


def test_date_out_of_range():
    m = decode_update(
        json.dumps({"update_id": 1, "message": message(1) | {"date": 10**15}}).encode()
    )
    with pytest.raises(ValueError, match="out of the datetime range"):
        m.message.date  # noqa: B018


def test_opaque_fields_and_unknown_members_raise():
    update = decode_update(wire("update.message.wide-sparse"))
    with pytest.raises(NotImplementedError, match=r"spike: Message\.animation not in spike set"):
        update.message.animation  # noqa: B018
    with pytest.raises(NotImplementedError, match=r"spike: Update\.poll"):
        update.poll  # noqa: B018
    unknown = message(1, forward_origin={"type": "brand_new", "date": 1})
    unknown["pinned_message"] = {"date": 5, "chat": chat(1)}  # a malformed `Message`
    m = decode_update(json.dumps({"update_id": 1, "message": unknown}).encode()).message
    with pytest.raises(NotImplementedError, match="UnknownMessageOrigin is C-19"):
        m.forward_origin  # noqa: B018
    with pytest.raises(NotImplementedError, match="UnknownMaybeInaccessibleMessage is C-19"):
        m.pinned_message  # noqa: B018


def test_raw_is_fresh_and_raw_json_is_the_wire_slice():
    raw = wire("update.realistic")
    update = decode_update(raw)
    assert update.raw == json.loads(raw)
    assert update.raw is not update.raw
    message = update.message
    first = message.raw
    first["text"] = "changed"
    first.clear()
    assert message.raw == json.loads(raw)["message"]
    assert json.loads(message.raw_json) == json.loads(raw)["message"]
    assert message.chat.raw_json in raw
    assert update.raw_json == raw.strip()
    # unknown fields stay in `.raw` (D105 is deferred: no attribute fallback)
    unknown = decode_update(wire("update.unknown-field"))
    assert unknown.message.raw["future_message_field"] == {"kind": "new", "value": 1}
    with pytest.raises(AttributeError):
        unknown.message.future_message_field  # noqa: B018


def test_gc_referents_list_each_owned_reference_once():
    bot = object()
    update = decode_update(wire("update.realistic"), bot)
    assert gc.get_referents(update) == [type(update), bot]
    message = update.message
    assert gc.get_referents(update) == [type(update), bot, message]
    chat_view, caption = message.chat, message.caption
    entities = message.caption_entities
    referents = gc.get_referents(message)
    assert referents[:2] == [type(message), bot]
    assert sorted(map(id, referents[2:])) == sorted(map(id, [chat_view, caption, entities]))
    keys = update.routing_keys()
    assert gc.get_referents(update) == [type(update), bot, message, keys]
    # an unbound view holds no bot
    assert gc.get_referents(decode_update(wire("update.realistic"))) == [views.Update]


def tp_clear(obj) -> None:
    get_slot = ctypes.pythonapi.PyType_GetSlot
    get_slot.restype = ctypes.c_void_p
    get_slot.argtypes = [ctypes.py_object, ctypes.c_int]
    # PYFUNCTYPE: tp_clear runs attached (CFUNCTYPE would release the GIL)
    clear = ctypes.PYFUNCTYPE(ctypes.c_int, ctypes.py_object)(
        get_slot(type(obj), 51)
    )  # Py_tp_clear
    assert clear(obj) == 0


def test_clear_drops_every_reference():
    bot = object()
    update = decode_update(wire("update.realistic"), bot)
    message = update.message
    message.chat  # noqa: B018
    update.routing_keys()
    tp_clear(message)
    assert gc.get_referents(message) == [type(message)]
    tp_clear(update)
    assert gc.get_referents(update) == [type(update)]
    # still readable: the cache refills
    assert update.message.chat.id == message.chat.id
    failed = decode_update(b'{"update_id": 1, "message": 5}', bot)
    failed.decode_error  # noqa: B018
    assert gc.get_referents(failed)[1] is bot
    tp_clear(failed)
    assert gc.get_referents(failed) == [type(failed)]


def test_cycles_through_the_bot_are_collected():
    class Bot:
        pass

    bot = Bot()
    bot.update = decode_update(wire("update.realistic"), bot)
    bot.message = bot.update.message
    alive = weakref.ref(bot)
    del bot
    gc.collect()
    assert alive() is None


@pytest.mark.parametrize(
    "child",
    [
        lambda u: u.message.from_user,
        lambda u: u.message.caption_entities[0],
        lambda u: u.message.photo[0],
    ],
    ids=["User", "MessageEntity", "PhotoSize"],
)
def test_cycles_through_small_views_are_collected_every_time(child):
    # a reused small view must still be GC-tracked (a pyo3 freelist reuses objects untracked)
    class Bot:
        pass

    for _ in range(3):
        bot = Bot()
        bot.child = child(decode_update(wire("update.realistic"), bot))
        assert gc.is_tracked(bot.child)
        alive = weakref.ref(bot)
        del bot
        gc.collect()
        assert alive() is None


def test_failed_update():
    raw = b'{"update_id": 42, "message": {"message_id": "x", "date": 1, "chat": {}}}'
    update = decode_update(raw, object())
    assert update.update_id == 42
    assert update.message is None
    assert update.edited_message is None
    assert update.channel_post is None
    assert update.callback_query is None
    assert update.raw == json.loads(raw)
    assert update.raw_json == raw
    error = update.decode_error
    assert isinstance(error, UpdateDecodeError)
    assert isinstance(error, ValueError)
    assert error is update.decode_error
    assert error.path == "message.message_id"
    assert error.message.startswith("expected int")
    assert str(error) == f"message.message_id: {error.message}"
    assert repr(error) == f"UpdateDecodeError({str(error)!r})"
    assert error.raw == raw
    assert error.update_id == 42
    keys = update.routing_keys()
    assert (keys.event_type, keys.command, keys.text) == (None, None, None)
    with pytest.raises(UpdateDecodeError):
        raise error
    # not even JSON: no id, and `.raw` raises
    broken = decode_update(b'{"update_id": ')
    assert broken.update_id is None
    assert broken.decode_error.path == "update_id"
    assert decode_update(b"[]").decode_error.path == ""
    with pytest.raises(ValueError):
        broken.raw  # noqa: B018
    assert decode_update(wire("update.text.small")).decode_error is None


def test_decode_updates_response():
    raw = wire("response.getUpdates.100.spike")
    bot = object()
    updates = decode_updates_response(raw, bot)
    assert isinstance(updates, tuple)
    assert [u.update_id for u in updates] == [u["update_id"] for u in json.loads(raw)["result"]]
    assert gc.get_referents(updates[0])[1] is bot
    # one bad element fails alone
    body = json.dumps({"ok": True, "result": [{"update_id": 1}, {"update_id": 2, "message": 5}]})
    good, bad = decode_updates_response(body.encode())
    assert good.decode_error is None
    assert bad.decode_error.update_id == 2
    with pytest.raises(ValueError, match="Telegram error 401: Unauthorized"):
        decode_updates_response(b'{"ok": false, "error_code": 401, "description": "Unauthorized"}')
    with pytest.raises(ValueError, match=r"Telegram error \?: "):
        decode_updates_response(b'{"ok": false}')
    with pytest.raises(ValueError):
        decode_updates_response(b'{"ok": tru')


def test_large_response_decodes_detached():
    # >= 1 MiB takes the `py.detach` path
    result = [json.loads(wire("update.realistic")) | {"update_id": i} for i in range(500)]
    raw = json.dumps({"ok": True, "result": result}).encode()
    assert len(raw) >= 1 << 20
    updates = decode_updates_response(raw)
    assert len(updates) == 500
    assert updates[-1].message.caption == result[-1]["message"]["caption"]


def test_concurrent_first_access_publishes_one_object():
    # R03 smoke (full suite in B-11): every thread gets the same `message` and `chat`
    for _ in range(20):
        update = decode_update(wire("update.realistic"))
        barrier = threading.Barrier(16)
        seen = []

        def read(update=update, barrier=barrier, seen=seen):
            barrier.wait()
            message = update.message
            seen.append((message, message.chat, message.caption_entities))

        threads = [threading.Thread(target=read) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len({tuple(map(id, s)) for s in seen}) == 1


def test_no_deprecation_warning_on_reads():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        same(
            decode_update(wire("update.realistic")),
            v3.Update.model_validate_json(wire("update.realistic")),
            "update",
        )

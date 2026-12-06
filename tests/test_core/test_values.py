"""B-06: value semantics and the native serialization API of the spike views (D91-D95, D108)."""

import copy
import gc
import inspect
import json
import pickle
import sys
import weakref
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aiogram import _core
from aiogram.client.default import Default

views = _core.views
decode_update = _core.decode.decode_update

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

REALISTIC = (CORPUS / "update.realistic.json").read_bytes().strip()
NOW = datetime(2024, 1, 1, tzinfo=UTC)

# the abstract Bot API bases (B-08) have no constructor and no data
ABSTRACT = {"TelegramObject", "MaybeInaccessibleMessage", "MessageOrigin"}
CLASSES = [
    getattr(views, name)
    for name in sorted(views.__all__)
    if name not in {*ABSTRACT, "RoutingKeys", "_load"}
]


class Bot:
    """Any object can be a view's bot."""


def user(n=1, **extra):
    return views.User(id=n, is_bot=False, first_name=f"U{n}", **extra)


def chat(n=1, **extra):
    return views.Chat(id=n, type="private", **extra)


def message(**fields):
    return views.Message(**{"message_id": 1, "date": NOW, "chat": chat(), **fields})


def wire_update():
    return decode_update(REALISTIC)


def constructed_update():
    return views.Update(
        update_id=1,
        message=message(
            from_user=user(),
            text="hi",
            entities=[views.MessageEntity(type="bold", offset=0, length=2)],
            tag="extra",
        ),
    )


def replaced_update():
    return wire_update().replace(update_id=2)


ORIGINS = {
    "wire": wire_update,
    "wire-child": lambda: wire_update().message,
    "from_json": lambda: views.Update.from_json(REALISTIC),
    "constructed": constructed_update,
    "constructed-child": lambda: constructed_update().message,
    "replaced": replaced_update,
    "replaced-constructed": lambda: constructed_update().replace(update_id=3),
}


# -- the R05 acceptance table ----------------------------------------------------------------------


@pytest.mark.parametrize("make", ORIGINS.values(), ids=ORIGINS.keys())
def test_round_trips_raw_json_and_hashing(make):
    x = make()
    cls = type(x)
    assert cls.from_json(x.to_json()) == x
    assert cls.from_dict(x.to_dict()) == x
    assert pickle.loads(pickle.dumps(x)) == x
    again = make()
    assert again == x
    assert hash(again) == hash(x)
    assert len({x, again}) == 1
    assert json.loads(x.to_json()) == x.to_dict()


def test_raw_json_of_wire_objects_is_the_received_bytes():
    raw = b'{"id": 1, "is_bot": false, "first_name": "a\\/b", "last_name": null}'
    wire = views.User.from_json(raw)
    assert wire.raw_json == raw
    assert wire.raw == json.loads(raw)
    assert wire.to_json() == b'{"id":1,"is_bot":false,"first_name":"a/b"}'
    assert pickle.loads(pickle.dumps(wire)).raw_json == raw
    update = wire_update()
    assert update.raw_json == REALISTIC
    assert update.to_dict() == json.loads(REALISTIC)


@pytest.mark.parametrize("make", [constructed_update, replaced_update])
def test_raw_json_of_constructed_and_replaced_objects_is_canonical(make):
    x = make()
    assert x.raw_json == x.to_json()
    assert x.message.raw_json == x.message.to_json()
    assert x.raw == x.to_dict()
    assert x.raw is not x.raw
    assert pickle.loads(pickle.dumps(x)).raw_json == x.to_json()


def test_replace_drops_the_original_bytes():
    update = wire_update()
    replaced = update.replace(update_id=99)
    assert replaced.update_id == 99
    assert json.loads(replaced.raw_json)["update_id"] == 99
    assert pickle.loads(pickle.dumps(replaced)).update_id == 99
    assert replaced != update
    assert replaced.replace(update_id=update.update_id) == update
    # `None` unsets a field; unknown names are extras
    message = update.message.replace(caption=None, tag=[1])
    assert message.caption is None
    assert message.raw["tag"] == [1]
    assert update.__replace__(update_id=99) == replaced
    if sys.version_info >= (3, 13):
        assert copy.replace(update, update_id=99) == replaced  # noqa: TID251  gated above


# -- seeding (D53) ---------------------------------------------------------------------------------


def test_seeding_keeps_identity_of_unbound_instances():
    m = message(text="x")
    update = views.Update(update_id=1, message=m)
    assert update.message is m
    e1 = views.MessageEntity(type="bold", offset=0, length=1)
    seeded = message(entities=[e1, {"type": "italic", "offset": 1, "length": 1}])
    assert seeded.entities[0] is e1
    assert seeded.entities[1].type == "italic"
    assert seeded.entities is seeded.entities
    button = views.InlineKeyboardButton(text="b", callback_data="c")
    markup = views.InlineKeyboardMarkup(inline_keyboard=[[button, {"text": "d", "url": "u"}]])
    assert markup.inline_keyboard[0][0] is button
    assert markup.inline_keyboard[0][1].url == "u"
    # through `from_dict` and `replace` too
    assert views.Update.from_dict({"update_id": 1, "message": m}).message is m
    c = chat(2)
    assert m.replace(chat=c).chat is c


def test_seeding_follows_the_binding():
    bot, other = Bot(), Bot()
    bound = decode_update(REALISTIC, bot).message
    # an unbound parent does not take a bound child: equal data, a fresh view
    unbound_parent = views.Update(update_id=1, message=bound)
    assert unbound_parent.message is not bound
    assert unbound_parent.message == bound
    # the same bot seeds, another bot does not
    assert views.Update.from_dict({"update_id": 1, "message": bound}, bot=bot).message is bound
    fresh = views.Update.from_dict({"update_id": 1, "message": bound}, bot=other).message
    assert fresh is not bound
    assert fresh.bot is other
    # list fields: a non-seedable element is a fresh view
    entity = decode_update(REALISTIC, bot).message.caption_entities[0]
    mixed = message(entities=[entity])
    assert mixed.entities[0] is not entity
    assert mixed.entities[0] == entity


# -- equality and hashing (D84, D108) --------------------------------------------------------------


def test_equality_ignores_the_binding_and_is_class_strict():
    a, b = decode_update(REALISTIC, Bot()), decode_update(REALISTIC, Bot())
    assert a == b
    assert hash(a) == hash(b)
    assert (a != b) is False
    assert user() != chat()
    assert user() != user(2)
    assert user() != {"id": 1}
    assert (user() == 1) is False
    with pytest.raises(TypeError):
        user() < user()  # noqa: B015


def test_equality_is_key_order_and_escape_independent():
    raw = b'{"first_name": "a\\/b\\u00e9", "is_bot": false, "id": 1, "x": {"b": 1, "a": null}}'
    assert views.User.from_json(raw) == views.User(
        id=1, is_bot=False, first_name="a/bé", x={"b": 1}
    )


def test_unhashable_extras_name_the_field():
    with pytest.raises(TypeError, match=r"User\.tags"):
        hash(user(tags=[1]))
    with pytest.raises(TypeError, match=r"Chat\.meta"):
        hash(message(chat=chat(meta={"a": 1})))
    assert hash(user(tag="x")) == hash(user(tag="x"))


# -- constructors ----------------------------------------------------------------------------------


def test_constructors_are_keyword_only_with_signatures():
    for cls in CLASSES:
        signature = inspect.signature(cls)
        params = list(signature.parameters.values())
        assert params[-1].kind is inspect.Parameter.VAR_KEYWORD, cls
        assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params[:-1]), cls
        assert "Default" not in str(signature), cls
        with pytest.raises(TypeError):
            cls(1)
    message_sig = inspect.signature(views.Message).parameters
    assert message_sig["from_user"].default is None
    assert message_sig["message_id"].default is inspect.Parameter.empty
    assert inspect.signature(views.LinkPreviewOptions).parameters["is_disabled"].default is ...
    assert inspect.signature(views.MessageOriginUser).parameters["type"].default == "user"


def test_extras_must_be_json_shaped():
    with pytest.raises(TypeError, match=r"Message\.tag"):
        views.Message(text="x", tag=object())
    with pytest.raises(TypeError, match=r"Message\.tag"):
        message(tag={1: "x"})
    with pytest.raises(TypeError):
        message(tag=[datetime.now()])
    value = {"a": [1, 2.5, True, None, "s"], "b": {"c": (1,)}}
    assert message(tag=value).raw["tag"] == {"a": [1, 2.5, True, None, "s"], "b": {"c": [1]}}


def test_nesting_deeper_than_128_levels_is_a_value_error():
    deep: list = []
    for _ in range(200):
        deep = [deep]
    with pytest.raises(ValueError, match="128"):
        message(tag=deep)
    nested: dict = {}
    for _ in range(200):
        nested = {"k": nested}
    with pytest.raises(ValueError, match="128"):
        views.User.from_dict({"id": 1, "is_bot": False, "first_name": "a", "tag": nested})
    with pytest.raises(ValueError, match="128"):
        views.User.from_json(
            json.dumps({"id": 1, "is_bot": False, "first_name": "a", "t": nested})
        ).to_json()
    shallow: list = []
    for _ in range(100):
        shallow = [shallow]
    assert message(tag=shallow).raw["tag"] == shallow


def test_reserved_names_are_type_errors():
    for name in (
        "bot",
        "raw",
        "raw_json",
        "to_json",
        "to_dict",
        "from_json",
        "from_dict",
        "replace",
    ):
        with pytest.raises(TypeError, match="reserved"):
            user(**{name: 1})
    for name in ("as_", "model_dump", "model_copy", "model_extra", "model_fields"):
        with pytest.raises(TypeError, match="reserved"):
            user(**{name: 1})
    with pytest.raises(TypeError, match="reserved"):
        user().replace(bot=1)
    # a prefix is no reserved name (D109), and `from_dict` takes wire data
    assert user(model_custom="x").raw["model_custom"] == "x"
    assert (
        views.User.from_dict({"id": 1, "is_bot": False, "first_name": "a", "raw": 1}).raw["raw"]
        == 1
    )


def test_validation_errors_are_value_errors():
    with pytest.raises(ValueError, match="first_name"):
        views.User(id=1, is_bot=False)
    with pytest.raises(ValueError):
        views.User(id="x", is_bot=False, first_name="a")
    with pytest.raises(ValueError):
        message(chat="not an object")
    with pytest.raises(TypeError, match="expected Chat, got User"):
        message(chat=user())
    with pytest.raises(TypeError, match="expected MaybeInaccessibleMessage"):
        views.CallbackQuery(id="q", from_user=user(), chat_instance="c", message=user())
    with pytest.raises(TypeError, match="dict"):
        views.User.from_dict([1])
    with pytest.raises(TypeError, match="keys must be str"):
        views.User.from_dict({1: 2})
    with pytest.raises(TypeError, match="keys must be str"):
        message(chat={1: 2})
    with pytest.raises(ValueError, match="must be"):
        views.MessageOriginUser(type="chat", date=NOW, sender_user=user())


def test_dates_follow_b17():
    naive = datetime(2024, 5, 6, 7, 8, 9)  # noqa: DTZ001  naive is local time (B17)
    assert message(date=naive).to_dict()["date"] == round(naive.timestamp())
    assert message(date=NOW).date == NOW
    for value, expected in [(0.5, 0), (1.5, 2), (2.5, 2), (-0.5, 0), (10, 10)]:
        assert message(date=value).to_dict()["date"] == expected
    with pytest.raises(TypeError, match="timedelta"):
        message(date=timedelta(days=1))
    with pytest.raises(ValueError, match="out of range"):
        message(date=float("inf"))
    with pytest.raises(ValueError):
        message(date="yesterday")


def test_from_and_from_user_are_accepted_everywhere():
    a = message(from_user=user())
    b = views.Message(message_id=1, date=NOW, chat=chat(), **{"from": user()})
    assert a == b
    assert a.to_dict()["from"]["id"] == 1
    assert "from_user" not in a.to_dict()
    nested = views.Update.from_dict(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": NOW,
                "chat": {"id": 1, "type": "private"},
                "from_user": {"id": 1, "is_bot": False, "first_name": "U1"},
            },
        }
    )
    assert nested.message == a
    assert nested.to_json() == views.Update(update_id=1, message=a).to_json()


def test_unions_from_dicts_and_instances():
    origin = message(
        forward_origin={
            "type": "user",
            "date": NOW,
            "sender_user": {"id": 1, "is_bot": False, "first_name": "U1"},
        }
    )
    assert type(origin.forward_origin) is views.MessageOriginUser
    assert origin.forward_origin.sender_user == user()
    hidden = views.MessageOriginHiddenUser(date=NOW, sender_user_name="H")
    assert message(forward_origin=hidden).forward_origin is hidden
    assert hidden.to_dict()["type"] == "hidden_user"
    inaccessible = views.InaccessibleMessage(chat=chat(), message_id=1)
    assert inaccessible.date == 0
    query = views.CallbackQuery(id="q", from_user=user(), chat_instance="c", message=inaccessible)
    assert query.message is inaccessible
    as_dict = views.CallbackQuery.from_dict(query.to_dict())
    assert type(as_dict.message) is views.InaccessibleMessage
    accessible = views.CallbackQuery(
        id="q",
        from_user=user(),
        chat_instance="c",
        message={"message_id": 2, "date": NOW, "chat": {"id": 1, "type": "private"}},
    )
    assert type(accessible.message) is views.Message
    unknown = message(forward_origin={"type": "future", "date": 1})
    assert unknown.to_dict()["forward_origin"] == {"date": 1, "type": "future"}
    assert views.Message.from_json(unknown.to_json()) == unknown


def test_default_sentinels_are_unset():
    options = views.LinkPreviewOptions(is_disabled=Default("link_preview_is_disabled"), url="u")
    assert options.to_dict() == {"url": "u"}
    assert options.is_disabled is None
    params = views.ReplyParameters(message_id=1, quote_parse_mode=Default("parse_mode"))
    assert params.to_dict() == {"message_id": 1}


# an explicit None on a field with a bot default is part of the value (3.x: it cancels the default)
NULLABLE = [
    (views.ReplyParameters, {"message_id": 1}, "allow_sending_without_reply"),
    (views.ReplyParameters, {"message_id": 1}, "quote_parse_mode"),
    (views.LinkPreviewOptions, {"url": "u"}, "is_disabled"),
    (views.LinkPreviewOptions, {"url": "u"}, "prefer_small_media"),
    (views.LinkPreviewOptions, {"url": "u"}, "prefer_large_media"),
    (views.LinkPreviewOptions, {"url": "u"}, "show_above_text"),
]


@pytest.mark.parametrize(("cls", "base", "field"), NULLABLE)
def test_an_explicit_none_on_a_defaulted_field_is_kept(cls, base, field):
    null = cls(**base, **{field: None})
    unset = cls(**base)
    assert getattr(null, field) is None
    assert null.to_dict() == {**base, field: None}
    assert json.loads(null.to_json()) == {**base, field: None}
    assert null.raw_json == null.to_json()
    assert null != unset
    assert hash(null) != hash(unset)
    assert null == cls.from_dict({**base, field: None})
    assert null == cls.from_json(json.dumps({field: None, **base}))
    assert hash(null) == hash(cls.from_json(json.dumps({field: None, **base})))
    assert f"{field}=None" in repr(null)
    # pickle, copy and replace keep it; Default(...) unsets it again
    assert pickle.loads(pickle.dumps(null)) == null
    assert copy.copy(null) is null
    assert copy.deepcopy(null) is null
    assert null.replace(**base) == null
    assert unset.replace(**{field: None}) == null
    assert null.replace(**{field: Default("x")}) == unset


def test_an_explicit_none_elsewhere_still_unsets():
    params = views.ReplyParameters(message_id=1, quote_position=None, quote=None)
    assert params == views.ReplyParameters(message_id=1)
    assert params.to_json() == b'{"message_id":1}'
    wire = views.ReplyParameters.from_json(b'{"message_id":1,"quote":null}')
    assert wire == params
    assert wire.to_json() == b'{"message_id":1}'
    assert views.ReplyParameters(message_id=1, quote_parse_mode="HTML").replace(
        quote_parse_mode=None
    ).to_dict() == {"message_id": 1, "quote_parse_mode": None}


def test_an_explicit_none_survives_re_mounting():
    options = views.LinkPreviewOptions(url="u", is_disabled=None)
    # a view passed to a constructor, a nested dict, and wire bytes: one canonical form
    mounted = message(link_preview_options=options)
    from_dict = message(link_preview_options={"url": "u", "is_disabled": None})
    wire = views.Message.from_json(mounted.to_json())
    for msg in (mounted, from_dict, wire):
        assert msg.link_preview_options == options
        assert msg.link_preview_options.to_dict() == {"is_disabled": None, "url": "u"}
        assert json.loads(msg.to_json())["link_preview_options"] == {
            "is_disabled": None,
            "url": "u",
        }
    assert mounted == from_dict == wire
    assert hash(mounted) == hash(wire)
    assert mounted != message(link_preview_options=views.LinkPreviewOptions(url="u"))
    assert pickle.loads(pickle.dumps(wire)).link_preview_options == options
    # the child view of a parent re-mounted into a new parent
    again = message(link_preview_options=wire.link_preview_options)
    assert again == mounted
    assert again.replace(link_preview_options=None).to_dict().get("link_preview_options") is None


def test_reply_parameters_view():
    entity = views.MessageEntity(type="bold", offset=0, length=1)
    params = views.ReplyParameters(
        message_id=1,
        chat_id="@chan",
        allow_sending_without_reply=True,
        quote="q",
        quote_parse_mode="HTML",
        quote_entities=[entity],
        quote_position=3,
        checklist_task_id=4,
        poll_option_id="p",
        ephemeral_message_id=5,
        quote_rich_texts=[{"type": "plain"}],
    )
    assert (params.message_id, params.chat_id, params.allow_sending_without_reply) == (
        1,
        "@chan",
        True,
    )
    assert (params.quote, params.quote_parse_mode, params.quote_position) == ("q", "HTML", 3)
    assert params.quote_entities == (entity,)
    assert (params.checklist_task_id, params.poll_option_id, params.ephemeral_message_id) == (
        4,
        "p",
        5,
    )
    assert params.chat_id is params.chat_id
    assert views.ReplyParameters(chat_id=-100).chat_id == -100
    with pytest.raises(NotImplementedError):
        params.quote_rich_texts  # noqa: B018
    assert params.raw["quote_rich_texts"] == [{"type": "plain"}]


# -- the native API --------------------------------------------------------------------------------


def test_from_json_and_from_dict():
    bot = Bot()
    update = views.Update.from_json(REALISTIC.decode(), bot=bot)
    assert update == wire_update()
    assert update.bot is bot
    assert update.message.bot is bot
    assert views.Update.from_dict(json.loads(REALISTIC), bot=bot).bot is bot
    assert views.Update.from_json(REALISTIC).bot is None
    with pytest.raises(TypeError, match="bytes or str"):
        views.Update.from_json(1)
    with pytest.raises(ValueError, match="Update"):
        views.Update.from_json(b'{"update_id": "x"}')
    with pytest.raises(ValueError):
        views.User.from_json(b"[")
    # `TelegramObject` itself is abstract
    for call in (
        lambda: views.TelegramObject.from_json(b"{}"),
        lambda: views.TelegramObject.from_dict({}),
        views.TelegramObject,
    ):
        with pytest.raises(TypeError):
            call()


def test_to_dict_is_the_wire_shape():
    m = message(from_user=user(), caption=None, text="t")
    tree = m.to_dict()
    assert tree == {
        "message_id": 1,
        "date": int(NOW.timestamp()),
        "chat": {"id": 1, "type": "private"},
        "from": {"id": 1, "is_bot": False, "first_name": "U1"},
        "text": "t",
    }
    assert m.to_dict() is not tree
    assert list(tree) == ["message_id", "date", "chat", "from", "text"]
    # known fields in table order, then extras sorted
    assert list(user(z=1, a=2).to_dict()) == ["id", "is_bot", "first_name", "a", "z"]


def test_replace_keeps_the_binding():
    bot = Bot()
    replaced = decode_update(REALISTIC, bot).message.replace(caption="x")
    assert replaced.bot is bot
    assert replaced.chat.bot is bot
    assert message().replace(text="x").bot is None


def test_pickle_drops_the_binding_and_uses_the_core_loader():
    bot = Bot()
    update = decode_update(REALISTIC, bot)
    loaded = pickle.loads(pickle.dumps(update))
    assert loaded == update
    assert loaded.bot is None
    loader, (name, data) = update.__reduce__()
    assert loader is views._load
    assert (name, data) == ("Update", REALISTIC)
    with pytest.raises(ValueError, match="unknown type"):
        views._load("Nope", b"{}")


def test_failed_updates():
    raw = b'{"update_id": 1, "message": {"message_id": "x"}}'
    failed = decode_update(raw)
    with pytest.raises(ValueError, match="decode_error"):
        failed.to_json()
    with pytest.raises(ValueError, match="decode_error"):
        failed.to_dict()
    with pytest.raises(ValueError, match="did not decode"):
        pickle.dumps(failed)
    assert failed == decode_update(raw)
    assert hash(failed) == hash(decode_update(raw))
    assert failed != wire_update()
    assert wire_update() != failed
    assert repr(failed) == "Update(<failed>)"


def test_repr_uses_python_names():
    assert repr(user(tag="x")) == "User(id=1, is_bot=False, first_name='U1', tag='x')"
    text = repr(message(from_user=user(), text="t", sticker={"file_id": "s"}))
    assert text.startswith(
        "Message(message_id=1, date=datetime.datetime(2024, 1, 1, 0, 0, tzinfo="
    )
    assert "from_user=User(id=1" in text
    assert "sticker={'file_id': 's'}" in text
    assert repr(wire_update()).startswith("Update(update_id=")


# -- GC: constructed and seeded objects -------------------------------------------------------------


def minimal(cls):
    """A small wire-shaped tree of `cls`."""
    trees = {
        "Update": {
            "update_id": 1,
            "message": {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}},
        },
        "Message": {
            "message_id": 1,
            "date": 1,
            "chat": {"id": 1, "type": "private"},
            "entities": [{"type": "bold", "offset": 0, "length": 1}],
        },
        "User": {"id": 1, "is_bot": False, "first_name": "a"},
        "Chat": {"id": 1, "type": "private"},
        "MessageEntity": {
            "type": "mention",
            "offset": 0,
            "length": 1,
            "user": {"id": 1, "is_bot": False, "first_name": "a"},
        },
        "PhotoSize": {"file_id": "f", "file_unique_id": "u", "width": 1, "height": 1},
        "TextQuote": {
            "text": "t",
            "position": 0,
            "entities": [{"type": "bold", "offset": 0, "length": 1}],
        },
        "InlineKeyboardMarkup": {"inline_keyboard": [[{"text": "b", "url": "u"}]]},
        "InlineKeyboardButton": {"text": "b", "url": "u"},
        "CallbackQuery": {
            "id": "q",
            "from": {"id": 1, "is_bot": False, "first_name": "a"},
            "chat_instance": "c",
        },
        "InaccessibleMessage": {"chat": {"id": 1, "type": "private"}, "message_id": 1, "date": 0},
        "MessageOriginUser": {
            "date": 1,
            "sender_user": {"id": 1, "is_bot": False, "first_name": "a"},
        },
        "MessageOriginHiddenUser": {"date": 1, "sender_user_name": "h"},
        "MessageOriginChat": {"date": 1, "sender_chat": {"id": 1, "type": "group"}},
        "MessageOriginChannel": {"date": 1, "chat": {"id": 1, "type": "channel"}, "message_id": 1},
        "LinkPreviewOptions": {"url": "u"},
        "ReplyParameters": {
            "message_id": 1,
            "quote_entities": [{"type": "bold", "offset": 0, "length": 1}],
        },
    }
    return trees[cls.__name__]


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_cycles_through_constructed_and_seeded_objects_are_collected(cls):
    for _ in range(3):
        bot = Bot()
        bot.obj = cls.from_dict(minimal(cls), bot=bot)
        bot.seeded = views.Update.from_dict(
            {"update_id": 1, "message": views.Message.from_dict(minimal(views.Message), bot=bot)},
            bot=bot,
        )
        assert bot.seeded.message.entities[0].type == "bold"
        assert gc.is_tracked(bot.obj)
        alive = weakref.ref(bot)
        del bot
        gc.collect()
        assert alive() is None


def test_gc_referents_of_a_seeded_object():
    m = message()
    update = views.Update(update_id=1, message=m)
    assert gc.get_referents(update) == [views.Update, m]
    bot = Bot()
    bound = views.Update.from_dict({"update_id": 1}, bot=bot)
    assert gc.get_referents(bound) == [views.Update, bot]


def test_views_have_the_telegram_object_base():
    for cls in CLASSES:
        assert issubclass(cls, views.TelegramObject)
        assert cls.__module__ == "aiogram.types"
    assert views.TelegramObject.__module__ == "aiogram.types"


def test_wrong_shapes_reach_the_decoder():
    for bad in (
        {"entities": "x"},
        {"reply_markup": {"inline_keyboard": "x"}},
        {"entities": [1]},
    ):
        with pytest.raises(ValueError):
            message(**bad)
    # a malformed union member is absorbed as `Unknown…` (D107), the getter is C-19's
    absorbed = message(forward_origin="x")
    assert absorbed.to_dict()["forward_origin"] == "x"
    with pytest.raises(NotImplementedError):
        absorbed.forward_origin  # noqa: B018
    big = 2**70
    assert user(tag=big).raw["tag"] == big
    assert (
        views.User.from_json(
            f'{{"id": 1, "is_bot": false, "first_name": "a", "t": {big}}}'
        ).to_dict()["t"]
        == big
    )


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_every_class_round_trips(cls):
    obj = cls.from_dict(minimal(cls))
    assert type(obj) is cls
    assert pickle.loads(pickle.dumps(obj)) == obj
    assert cls.from_json(obj.to_json()) == obj
    assert cls(**obj.to_dict()) == obj
    assert repr(obj).startswith(f"{cls.__name__}(")
    assert hash(obj) == hash(cls.from_json(obj.raw_json))


def test_encoder_edge_paths():
    e1, e2 = (views.MessageEntity(type="bold", offset=0, length=n) for n in (1, 2))
    with pytest.raises(ValueError):
        message(entities=[None])
    with pytest.raises(TypeError, match="expected MessageEntity"):
        message(entities=e1)
    with pytest.raises(TypeError, match=r"entities\[0\]"):
        message(entities=[object()])
    with pytest.raises(TypeError, match=r"Message\.tag"):
        message(tag={"a": {1: 2}})
    # no `date`: the union picks `Message`, which fails and is absorbed as `Unknown…` (D107)
    query = views.CallbackQuery(
        id="q",
        from_user=user(),
        chat_instance="c",
        message={"chat": {"id": 1, "type": "private"}, "message_id": 1},
    )
    with pytest.raises(NotImplementedError):
        query.message  # noqa: B018
    assert message(chat={"id": 1, "type": "private", "title": None}).chat.title is None
    deep: dict = {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}}
    for _ in range(140):
        deep = {
            "message_id": 1,
            "date": 1,
            "chat": {"id": 1, "type": "private"},
            "reply_to_message": deep,
        }
    with pytest.raises(ValueError, match="128"):
        views.Message.from_dict(deep)
    # two list fields seeded at once share one fresh view of the new document
    both = message(
        entities=[e1, {"type": "italic", "offset": 0, "length": 1}],
        caption_entities=[e2, {"type": "code", "offset": 0, "length": 1}],
    )
    assert both.entities[0] is e1
    assert both.caption_entities[0] is e2
    assert both.caption_entities[1].type == "code"


# -- review regressions (Codex, B-06) --------------------------------------------------------------


def test_the_last_alias_wins_for_seeds_too():
    u1, u2 = user(1), user(2)
    m = views.Message(message_id=1, date=NOW, chat=chat(), **{"from": u1, "from_user": u2})
    assert m.from_user is u2
    assert m.to_dict()["from"]["id"] == 2


def test_fixed_values_are_checked_by_from_json():
    with pytest.raises(ValueError, match=r"InaccessibleMessage\.date must be 0"):
        views.InaccessibleMessage.from_json(
            b'{"chat": {"id": 1, "type": "private"}, "message_id": 1, "date": 42}'
        )
    with pytest.raises(ValueError, match=r"MessageOriginUser\.type must be"):
        views.MessageOriginUser.from_json(
            b'{"type": "chat", "date": 1, "sender_user": {"id": 1, "is_bot": false, "first_name": "a"}}'
        )
    assert views.InaccessibleMessage(chat=chat(), message_id=1).to_dict()["date"] == 0


def test_canonical_form_is_stable_for_an_escaped_union_tag():
    tag = "\\u0075ser"  # `user`, escaped: the decoder reads an unknown tag
    raw = (
        '{"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}, "forward_origin": '
        '{"sender_user": {"id": 1, "is_bot": false, "first_name": "a"}, "date": 1, "type": "'
        + tag
        + '"}}'
    )
    m = views.Message.from_json(raw)
    again = views.Message.from_json(m.to_json())
    assert again.to_json() == m.to_json()
    assert again == m


def test_hashability_counts_surviving_members_only():
    wire = views.User.from_json(
        b'{"id": 1, "is_bot": false, "first_name": "a", "tag": [], "tag": 1}'
    )
    assert wire == user(1, tag=1).replace(first_name="a")
    assert hash(wire) == hash(views.User(id=1, is_bot=False, first_name="a", tag=1))
    nested = views.Message.from_json(
        b'{"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private", "x": []},'
        b' "chat": {"id": 1, "type": "private"}}'
    )
    assert isinstance(hash(nested), int)


def test_repr_of_an_unknown_union_member_uses_its_json():
    m = message(forward_origin={"type": "future", "date": 1})
    assert "forward_origin={'date': 1, 'type': 'future'}" in repr(m)


# -- review regressions (/code-review high, B-06) ----------------------------------------------------


def test_a_union_member_must_read_back_as_itself():
    m0 = views.Message(message_id=7, date=0, chat=chat(), text="x")
    with pytest.raises(ValueError, match="InaccessibleMessage"):
        message(pinned_message=m0)
    with pytest.raises(ValueError, match="InaccessibleMessage"):
        views.CallbackQuery(id="q", from_user=user(), chat_instance="c", message=m0)
    # a dict too: its written selector picks the member (0.4 rounds to 0)
    with pytest.raises(ValueError, match="reads as InaccessibleMessage"):
        views.CallbackQuery(
            id="q",
            from_user=user(),
            chat_instance="c",
            message={"chat": {"id": 1, "type": "private"}, "message_id": 1, "date": 0.4},
        )
    query = views.CallbackQuery(
        id="q",
        from_user=user(),
        chat_instance="c",
        message={"chat": {"id": 1, "type": "private"}, "message_id": 1, "date": 0},
    )
    assert type(query.message) is views.InaccessibleMessage
    assert views.CallbackQuery.from_json(query.to_json()) == query


def test_deep_extras_compare_without_raising():
    deep = b"[" * 150 + b"]" * 150
    a = views.User.from_json(b'{"id": 1, "is_bot": false, "first_name": "a", "zz": ' + deep + b"}")
    b = views.User.from_json(b'{"id":1,"is_bot":false,"first_name":"a","zz":' + deep + b"}")
    assert (a == b) is False  # canonical form unavailable (D87, 128 levels): raw bytes decide
    assert a == views.User.from_json(a.raw_json)
    with pytest.raises(ValueError, match="128"):
        a.to_json()


def test_out_of_range_numbers_stay_valid_json():
    big = views.User.from_json(b'{"id": 1, "is_bot": false, "first_name": "a", "x": 1e400}')
    assert big.to_json() == b'{"id":1,"is_bot":false,"first_name":"a","x":1e400}'
    assert big.to_dict()["x"] == float("inf")
    with pytest.raises(ValueError, match=r"User\.x"):
        user(x=float("nan"))
    with pytest.raises(ValueError, match=r"User\.x"):
        user(x=[float("inf")])


def test_copies_are_the_object_itself():
    bound = decode_update(REALISTIC, Bot()).message
    assert copy.copy(bound) is bound
    assert copy.deepcopy(bound) is bound
    assert copy.deepcopy({"m": bound})["m"] is bound

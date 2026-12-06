"""B-09: the request encoder (`aiogram._core.encoder`): defaults, multipart, the value writer,
lazy text (D117)."""

import contextlib
import gc
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

import aiogram.methods as methods3
import aiogram.types as types3
from aiogram import Bot, _core
from aiogram.client.default import Default, DefaultBotProperties
from aiogram.warnings import AiogramUnknownParameterWarning

views = _core.views
SendMessage = _core.methods.SendMessage
_ValueProbe = _core.methods._ValueProbe
Defaults = _core.encoder.Defaults
JsonBody = _core.encoder.JsonBody
Multipart = _core.encoder.Multipart
encode = _core.encoder.encode

PROPS = {
    "parse_mode": "HTML",
    "protect_content": True,
    "link_preview_is_disabled": True,
    "allow_sending_without_reply": True,
}


def body(method, defaults=None, **kwargs):
    result = encode(method, defaults, **kwargs)
    assert isinstance(result, JsonBody)
    return json.loads(result.data)


def probe(**kwargs):
    return body(_ValueProbe(**kwargs), **kwargs.pop("enc", {}))


def three_x(props, **kwargs):
    """The 3.x request body for the same kwargs, as parsed JSON."""
    bot = Bot("42:TEST", default=DefaultBotProperties(**props))
    method = methods3.SendMessage(**kwargs)
    out = {}
    for key, value in method.model_dump(warnings=False).items():
        value = bot.session.prepare_value(value, bot=bot, files={})
        if value is None or key == "disable_web_page_preview":
            continue
        with contextlib.suppress(ValueError):
            value = json.loads(value)
        out[key] = value
    return out


def test_encode_plain_and_non_method():
    assert body(SendMessage(chat_id=1, text="hi")) == {"chat_id": 1, "text": "hi"}
    with pytest.raises(TypeError):
        encode(object())


def test_defaults_filled_and_overridden():
    d = Defaults(DefaultBotProperties(**PROPS))
    expected = {"chat_id": 1, "text": "hi", "parse_mode": "HTML", "protect_content": True}
    got = body(SendMessage(chat_id=1, text="hi"), d)
    assert got == expected | {"link_preview_options": {"is_disabled": True}}
    assert "parse_mode" not in body(SendMessage(chat_id=1, text="hi", parse_mode=None), d)
    assert body(SendMessage(chat_id=1, text="hi", parse_mode="Markdown"), d)["parse_mode"] == (
        "Markdown"
    )
    explicit = SendMessage(chat_id=1, text="hi", protect_content=Default("protect_content"))
    assert body(explicit, d)["protect_content"] is True
    for none in (Defaults(), Defaults(None)):
        assert body(SendMessage(chat_id=1, text="hi"), none) == {"chat_id": 1, "text": "hi"}
    assert body(SendMessage(chat_id=1, text="hi")) == {"chat_id": 1, "text": "hi"}


def test_pydantic_link_preview_default_matches_3x():
    props = {
        "link_preview": types3.LinkPreviewOptions(url="https://x"),
        "link_preview_prefer_small_media": True,
    }
    got = body(SendMessage(chat_id=1, text="hi"), Defaults(DefaultBotProperties(**props)))
    assert (
        got["link_preview_options"] == three_x(props, chat_id=1, text="hi")["link_preview_options"]
    )
    assert got["link_preview_options"]["prefer_small_media"] is True


@pytest.mark.parametrize(
    ("v4", "v3"),
    [
        (
            {"reply_parameters": views.ReplyParameters(message_id=1)},
            {"reply_parameters": types3.ReplyParameters(message_id=1)},
        ),
        (
            {"reply_parameters": views.ReplyParameters(message_id=1, quote_parse_mode="Markdown")},
            {
                "reply_parameters": types3.ReplyParameters(
                    message_id=1, quote_parse_mode="Markdown"
                )
            },
        ),
        (
            {"link_preview_options": views.LinkPreviewOptions(url="u")},
            {"link_preview_options": types3.LinkPreviewOptions(url="u")},
        ),
        (
            {"link_preview_options": views.LinkPreviewOptions(url="u", is_disabled=False)},
            {"link_preview_options": types3.LinkPreviewOptions(url="u", is_disabled=False)},
        ),
    ],
)
def test_nested_defaults_match_3x(v4, v3):
    props = PROPS | {"link_preview_prefer_small_media": True}
    got = body(SendMessage(chat_id=1, text="hi", **v4), Defaults(DefaultBotProperties(**props)))
    assert got == three_x(props, chat_id=1, text="hi", **v3)


DEFAULTED = {
    "reply_parameters": (
        "ReplyParameters",
        {"message_id": 1},
        (
            "allow_sending_without_reply",
            "quote_parse_mode",
        ),
    ),
    "link_preview_options": (
        "LinkPreviewOptions",
        {"url": "u"},
        (
            "is_disabled",
            "prefer_small_media",
            "prefer_large_media",
            "show_above_text",
        ),
    ),
}
ALL_PROPS = PROPS | {
    "link_preview_prefer_small_media": True,
    "link_preview_prefer_large_media": False,
    "link_preview_show_above_text": True,
}


@pytest.mark.parametrize(
    ("param", "field"),
    [(param, field) for param, (_, _, fields) in DEFAULTED.items() for field in fields],
)
def test_an_explicit_none_cancels_a_nested_default_as_in_3x(param, field):
    name, required, _ = DEFAULTED[param]
    v4 = {param: getattr(views, name)(**required, **{field: None})}
    v3 = {param: getattr(types3, name)(**required, **{field: None})}
    got = body(
        SendMessage(chat_id=1, text="hi", **v4), Defaults(DefaultBotProperties(**ALL_PROPS))
    )
    assert got == three_x(ALL_PROPS, chat_id=1, text="hi", **v3)
    assert field not in got[param]
    # the other defaulted fields still get the bot value
    assert len(got[param]) == len(required) + len(DEFAULTED[param][2]) - 1


def test_an_explicit_none_without_bot_defaults_is_left_out():
    params = views.ReplyParameters(message_id=1, quote_parse_mode=None)
    assert body(SendMessage(chat_id=1, text="hi", reply_parameters=params))[
        "reply_parameters"
    ] == {"message_id": 1}


def test_an_explicit_none_in_a_view_nested_deeper_is_left_out():
    # 3.x `prepare_value` drops None at every level; only the parameter's own view gets defaults.
    # No SendMessage parameter nests a bot-default type two levels deep, so a Message goes into
    # the generic `suggested_post_parameters` (3.x would reject the type: no oracle here)
    nested = views.Message(
        message_id=1,
        date=0,
        chat=views.Chat(id=1, type="private"),
        link_preview_options=views.LinkPreviewOptions(url="u", is_disabled=None),
    )
    got = body(
        SendMessage(chat_id=1, text="hi", suggested_post_parameters=nested),
        Defaults(DefaultBotProperties(**ALL_PROPS)),
    )
    assert got["suggested_post_parameters"]["link_preview_options"] == {"url": "u"}
    assert json.loads(nested.to_json())["link_preview_options"] == {
        "is_disabled": None,
        "url": "u",
    }


def test_multipart_single_and_two_files():
    f0 = types3.BufferedInputFile(b"a", "a.txt")
    f1 = types3.BufferedInputFile(b"b", "b.txt")
    d = Defaults(DefaultBotProperties(parse_mode="HTML"))
    m = SendMessage(
        chat_id=1, text="x", disable_notification=True, suggested_post_parameters={"f": f0}
    )
    result = encode(m, d)
    assert isinstance(result, Multipart)
    fields = dict(result.fields)
    assert fields["text"] == "x"
    assert fields["parse_mode"] == "HTML"
    assert fields["chat_id"] == "1"
    assert fields["disable_notification"] == "true"
    assert json.loads(fields["suggested_post_parameters"]) == {"f": "attach://file0"}
    assert result.files == (("file0", f0),)
    two = encode(SendMessage(chat_id=1, text="x", suggested_post_parameters={"f": [f0, f1]}))
    assert [n for n, _ in two.files] == ["file0", "file1"]
    assert "attach://file1" in dict(two.fields)["suggested_post_parameters"]


NOW = 1_700_000_000.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (timedelta(minutes=5), 1_700_000_300),
        (2.5, 2),
        (3.5, 4),
        (7, 7),
    ],
)
def test_until_date(value, expected):
    assert body(_ValueProbe(until_date=value), now=NOW) == {"until_date": expected}


@pytest.mark.parametrize(
    "dt",
    [
        datetime(2024, 5, 6, 7, 8, 9, 600_000),  # noqa: DTZ001
        datetime(2024, 5, 6, tzinfo=UTC),
    ],
)
def test_datetime_matches_3x(dt):
    bot = Bot("42:TEST")
    got = body(_ValueProbe(until_date=dt))["until_date"]
    assert got == round(dt.timestamp())
    assert str(got) == bot.session.prepare_value(dt, bot=bot, files={})


def test_generic_value():
    class Dictable:
        def to_dict(self):
            return {"k": 1, "n": None}

    dt = datetime(2024, 1, 2, tzinfo=UTC)
    got = body(_ValueProbe(value={"a": None, "b": [None, 1], "c": dt}))
    assert got == {"value": {"b": [1], "c": round(dt.timestamp())}}
    assert body(_ValueProbe(value=Dictable())) == {"value": {"k": 1}}
    assert body(_ValueProbe(value=views.ReplyParameters(message_id=3))) == {
        "value": {"message_id": 3}
    }
    assert body(_ValueProbe(value={"d": timedelta(seconds=10)}), now=NOW) == {
        "value": {"d": 1_700_000_010}
    }


def test_generic_value_rejects():
    with pytest.raises(ValueError):
        encode(_ValueProbe(value=float("nan")))
    deep = []
    for _ in range(140):
        deep = [deep]
    with pytest.raises(ValueError):  # refused at construction
        _ValueProbe(value=deep)

    class Deep:
        def to_dict(self):
            return {"v": deep}

    with pytest.raises(ValueError, match="deeper"):  # and at encode, behind a to_dict()
        encode(_ValueProbe(value=Deep()))


class Lazy:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __aiogram_render__(self, ctx):
        self.calls.append(ctx)
        return self.result


HTML = Defaults(DefaultBotProperties(parse_mode="HTML"))
ENT = {"type": "bold", "offset": 0, "length": 5}


def test_lazy_text_with_entities():
    lazy = Lazy(("hello", [ENT]))
    got = body(SendMessage(chat_id=1, text=lazy), HTML)
    assert got == {"chat_id": 1, "text": "hello", "entities": [ENT]}
    assert lazy.calls == [None]


def test_lazy_text_without_entities_keeps_default_parse_mode():
    lazy = Lazy(("hello", None))
    got = body(SendMessage(chat_id=1, text=lazy), HTML)
    assert got == {"chat_id": 1, "text": "hello", "parse_mode": "HTML"}
    assert len(lazy.calls) == 1


def test_lazy_text_render_hook():
    lazy = Lazy(("never", None))
    seen = []

    def render(obj):
        seen.append(obj)
        return ("hooked", None)

    assert body(SendMessage(chat_id=1, text=lazy), render=render)["text"] == "hooked"
    assert seen == [lazy]
    assert lazy.calls == []


@pytest.mark.parametrize("extra", [{"parse_mode": "HTML"}, {"entities": [ENT]}])
def test_lazy_text_conflicts(extra):
    with pytest.raises(ValueError, match="D117"):
        encode(SendMessage(chat_id=1, text=Lazy(("hello", [ENT])), **extra))


@pytest.mark.parametrize(
    "result",
    ["hello", ("hello",), ("a", None, 1), (1, None), ("a", "bold"), ("a", {"x": 1})],
)
def test_lazy_text_bad_render(result):
    with pytest.raises(TypeError, match="render must return"):
        encode(SendMessage(chat_id=1, text=Lazy(result)))


def test_snapshot_drops_an_unknown_nested_default_name():
    # 3.x `bot.default[name]` is `getattr(self, name, None)`: an unknown name is no value
    class Model:
        def model_dump(self, warnings):
            return {"url": "u", "x": Default("no_such_default")}

    props = DefaultBotProperties()
    props.link_preview = Model()
    assert body(SendMessage(chat_id=1, text="x"), Defaults(props))["link_preview_options"] == {
        "url": "u"
    }


def test_dict_mutated_by_to_dict_during_encode():
    # review fix: the writer walks a snapshot of the items, so a callback can't break it
    outer = {}

    class Grows:
        def to_dict(self):
            outer["late"] = 1
            return {"a": 1}

    outer["first"] = Grows()
    assert probe(value=outer)["value"]["first"] == {"a": 1}


def test_time_slot_with_nothing_to_write_is_left_out():
    assert probe(until_date=None, value=1) == {"value": 1}


def test_multipart_and_method_traverse_their_values():
    file = types3.BufferedInputFile(b"x", filename="f")
    result = encode(SendMessage(chat_id=1, text="x", suggested_post_parameters={"f": file}))
    assert isinstance(result, Multipart)
    assert {id(result.fields), id(result.files)} <= {id(r) for r in gc.get_referents(result)}
    name = f"extra_{uuid.uuid4().hex}"
    marker = ["m"]
    with pytest.warns(AiogramUnknownParameterWarning):
        method = SendMessage(chat_id=1, text="x", **{name: marker})
    assert any(r is marker for r in gc.get_referents(method))


def test_extra_none_is_left_out():
    name = f"extra_{uuid.uuid4().hex}"
    with pytest.warns(AiogramUnknownParameterWarning):
        method = SendMessage(chat_id=1, text="x", **{name: None})
    assert body(method) == {"chat_id": 1, "text": "x"}


@pytest.mark.parametrize(
    ("inner", "error"),
    [(float("nan"), ValueError), (object(), TypeError)],
)
def test_to_dict_values_are_checked_at_encode(inner, error):
    class Obj:
        def to_dict(self):  # called by `encode`, not by the constructor
            return {"a": inner}

    method = _ValueProbe(value=Obj())
    with pytest.raises(error):
        encode(method)


def test_generic_float():
    assert probe(value={"x": 1.5, "y": [0.1]}) == {"value": {"x": 1.5, "y": [0.1]}}


def test_timedelta_without_now_uses_the_clock():
    before = time.time()
    sent = probe(until_date=timedelta(minutes=5))["until_date"]
    assert before + 299 <= sent <= time.time() + 301


def test_snapshot_propagates_a_failing_default_lookup():
    class Model:
        def model_dump(self, warnings):
            return {"x": Default("boom")}

    class Props:
        __dataclass_fields__ = {"link_preview": None}  # noqa: RUF012
        link_preview = Model()

        @property
        def boom(self):
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        Defaults(Props())

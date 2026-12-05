"""B-09: the `SendMessage` constructor contract (D97, D99, D100)."""

import gc
import inspect
import uuid
import warnings
import weakref
from datetime import datetime, timedelta

import pytest

from aiogram import _core
from aiogram.client.default import Default
from aiogram.warnings import AiogramUnknownParameterWarning

views = _core.views
SendMessage = _core.methods.SendMessage
_ValueProbe = _core.methods._ValueProbe


def test_keyword_only_and_required_text():
    with pytest.raises(TypeError):
        SendMessage(1, "hi")
    with pytest.raises(TypeError):
        SendMessage(chat_id=1)
    with pytest.raises(TypeError):
        SendMessage(chat_id=1, text=None)
    params = inspect.signature(SendMessage).parameters
    assert params
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params.values())


def test_class_attributes():
    assert SendMessage.__api_method__ == "sendMessage"
    assert SendMessage.__module__ == "aiogram.methods"
    with pytest.raises(TypeError):

        class X(SendMessage):  # type: ignore[misc]
            pass


def test_getters_and_defaults():
    m = SendMessage(chat_id=1, text="hi", message_thread_id=3, disable_notification=True)
    assert (m.chat_id, m.text, m.message_thread_id, m.disable_notification) == (1, "hi", 3, True)
    assert m.parse_mode == Default("parse_mode")
    assert m.link_preview_options == Default("link_preview")
    assert m.protect_content == Default("protect_content")
    assert m.entities is None
    assert m.reply_markup is None
    assert m.message_effect_id is None
    m2 = SendMessage(chat_id=1, text="x")
    assert m.parse_mode is m2.parse_mode
    assert m.protect_content is m2.protect_content
    none = SendMessage(chat_id=1, text="x", parse_mode=None, protect_content=None)
    assert none.parse_mode is None
    assert none.protect_content is None


@pytest.mark.parametrize(
    ("param", "value"),
    [
        ("chat_id", True),
        ("chat_id", 1.5),
        ("message_thread_id", "x"),
        ("disable_notification", 1),
        ("text", 1),
        ("entities", [1]),
        ("entities", 1),
        ("reply_parameters", 1),
        ("reply_markup", views.LinkPreviewOptions()),
        ("suggested_post_parameters", object()),
        ("suggested_post_parameters", set()),
    ],
)
def test_type_errors(param, value):
    kwargs = {"chat_id": 1, "text": "hi", param: value}
    with pytest.raises(ValueError, match=rf"SendMessage\.{param}"):
        SendMessage(**kwargs)


def test_dicts_become_views():
    m = SendMessage(
        chat_id=1,
        text="hi",
        reply_parameters={"message_id": 1},
        entities=[
            {"type": "bold", "offset": 0, "length": 1},
            views.MessageEntity(type="italic", offset=1, length=1),
        ],
        reply_markup={"inline_keyboard": [[{"text": "a", "callback_data": "b"}]]},
        link_preview_options={"url": "u"},
    )
    assert isinstance(m.reply_parameters, views.ReplyParameters)
    assert isinstance(m.entities, tuple)
    assert all(isinstance(e, views.MessageEntity) for e in m.entities)
    assert isinstance(m.reply_markup, views.InlineKeyboardMarkup)
    assert isinstance(m.link_preview_options, views.LinkPreviewOptions)
    assert m.link_preview_options.url == "u"
    generic = SendMessage(chat_id=1, text="hi", reply_markup={"keyboard": [[{"text": "a"}]]})
    assert generic.reply_markup == {"keyboard": [[{"text": "a"}]]}


def test_unknown_kwarg_warns_once():
    name = f"x_{uuid.uuid4().hex}"
    with pytest.warns(AiogramUnknownParameterWarning, match=name) as record:
        SendMessage(chat_id=1, text="hi", **{name: 1})
    assert record[0].filename == __file__
    with warnings.catch_warnings(record=True) as again:
        warnings.simplefilter("always")
        SendMessage(chat_id=1, text="hi", **{name: 2})
    assert not again


def test_unknown_kwarg_not_json():
    with pytest.raises(TypeError, match="JSON-shaped"):
        SendMessage(chat_id=1, text="hi", **{f"y_{uuid.uuid4().hex}": object()})


def test_value_probe_until_date():
    naive = datetime(2020, 1, 1)  # noqa: DTZ001
    for value in (1, 1.5, naive, timedelta(seconds=1)):
        assert _ValueProbe(until_date=value).until_date == value
    with pytest.raises(ValueError, match="until_date"):
        _ValueProbe(until_date="x")


def test_cycle_through_method_is_collectable():
    class Holder:
        def to_dict(self):
            return {}

    holder = Holder()
    holder.method = SendMessage(chat_id=1, text="hi", suggested_post_parameters=holder)
    ref = weakref.ref(holder)
    del holder
    gc.collect()
    assert ref() is None


def test_unknown_kwarg_warns_again_after_a_failed_call():
    # review fix: the pair is recorded only once the warning was shown and the method built
    name = f"z_{uuid.uuid4().hex}"
    with pytest.raises(TypeError, match="missing required"):
        SendMessage(chat_id=1, **{name: 1})
    with warnings.catch_warnings():
        warnings.simplefilter("error", AiogramUnknownParameterWarning)
        for _ in range(2):  # an error-filtered warning raises, and keeps raising
            with pytest.raises(AiogramUnknownParameterWarning):
                SendMessage(chat_id=1, text="x", **{name: 1})
    with pytest.warns(AiogramUnknownParameterWarning, match=name):
        SendMessage(chat_id=1, text="x", **{name: 1})

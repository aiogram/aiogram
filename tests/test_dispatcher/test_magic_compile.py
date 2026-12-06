"""E-08: a magic filter step calls magic-filter 2.x's cached ``resolve`` with the event only."""

import asyncio
import inspect
import re
import threading
from types import SimpleNamespace
from typing import Any

import pytest

from aiogram import F
from aiogram.dispatcher.di import Binder
from aiogram.dispatcher.event.handler import FilterObject, HandlerObject
from aiogram.dispatcher.flags import check_flags
from aiogram.dispatcher.table import compile_filter
from aiogram.filters import Command, CommandObject, MagicData, SyncFilterMode, blocking, inline
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, Chat, Message, User
from aiogram.utils.magic_filter import AsFilterResultOperation, MagicFilter
from tests.test_dispatcher.test_di import AnswerInt, AnswerResolver

MODES = [SyncFilterMode.INLINE, SyncFilterMode.THREAD]

EVENTS = [
    SimpleNamespace(text="hello", caption=None, from_user=SimpleNamespace(id=1, username="u")),
    SimpleNamespace(text=None, caption="photo", from_user=SimpleNamespace(id=2, username=None)),
    SimpleNamespace(text="42", caption=None, from_user=None),
    SimpleNamespace(data="item:7", message=None),
    SimpleNamespace(),
    Message(
        message_id=1,
        date=0,
        chat=Chat(id=1, type="private"),
        from_user=User(id=5, is_bot=False, first_name="A"),
        text="hello",
    ),
]

FILTERS = [
    F.text,
    F.text == "hello",
    F.text != "hello",
    ~F.text,
    ~~F.text,
    F.text | F.caption,
    F.text & F.from_user,
    F.from_user.id > 1,
    F.from_user.username.startswith("u"),
    F.text.len() > 3,
    F.text.in_({"hello", "42"}),
    F.text.regexp(r"^\d+$"),
    F.text.cast(int) > 10,
    F.text.func(str.upper),
    F.text.as_("value"),
    F.text.regexp(r"^(\w+)$").as_("match"),
    F.data.startswith("item:"),
    F.text[0] == "h",
]


def normalize(value: Any) -> Any:
    """``re.Match`` has no equality: compare its matched text."""
    if isinstance(value, re.Match):
        return value.group(0)
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items()}
    return value


async def run(magic: Any, mode: SyncFilterMode, event: Any, data: dict[str, Any]) -> Any:
    return await compile_filter(FilterObject(magic), mode).run(event, data)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("magic", FILTERS, ids=range(len(FILTERS)))
async def test_step_agrees_with_resolve(magic, mode):
    for event in EVENTS:
        expected = magic.resolve(event)
        result = await run(magic, mode, event, {"bot": None, "event_router": None})
        assert normalize(result) == normalize(expected)
        assert bool(result) is bool(expected)


@pytest.mark.parametrize("mode", MODES)
async def test_data_keys_never_reach_resolve(mode):
    # ``resolve(value)``: a data key named like its parameter must not be passed as a keyword
    event = SimpleNamespace(text="hello")
    assert await run(F.text == "hello", mode, event, {"value": "other"}) is True


@pytest.mark.parametrize("mode", MODES)
async def test_awaitable_result_fails_closed(mode):
    coroutines = []

    async def reject(value):  # pragma: no cover
        return False

    def make(value):
        coroutines.append(reject(value))
        return coroutines[-1]

    with pytest.raises(TypeError, match="returned an awaitable"):
        await run(F.func(make), mode, SimpleNamespace(), {})
    assert inspect.getcoroutinestate(coroutines[0]) == inspect.CORO_CLOSED


@pytest.mark.parametrize("mode", MODES)
async def test_future_result_fails_closed(mode):
    future = asyncio.get_running_loop().create_future()
    with pytest.raises(TypeError, match="returned an awaitable"):
        await run(F.func(lambda value: future), mode, SimpleNamespace(), {})
    assert not future.done()


@pytest.mark.parametrize(
    ("marker", "mode", "on_loop"),
    [
        (None, SyncFilterMode.INLINE, True),
        (None, SyncFilterMode.THREAD, False),
        (blocking, SyncFilterMode.INLINE, False),
        (inline, SyncFilterMode.THREAD, True),
    ],
)
async def test_magic_keeps_its_execution_kind(marker, mode, on_loop):
    magic = F.func(lambda value: threading.get_ident())
    callback = marker(magic) if marker else magic
    ident = await compile_filter(FilterObject(callback), mode).run(SimpleNamespace(), {})
    assert (ident == threading.get_ident()) is on_loop


class KwargsMagic(MagicFilter):
    """A subclass whose ``resolve`` would take data keywords and a G-01 resolved parameter."""

    def resolve(self, value: Any, answer: AnswerInt = 0, **kwargs: Any) -> Any:
        if answer or kwargs:
            return {"answer": answer, **kwargs}
        return super().resolve(value)


@pytest.mark.parametrize("mode", MODES)
async def test_magic_subclass_gets_the_event_only(mode):
    # Thread mode goes through ``_prepare_kwargs`` (``varkw``); the binder reads ``annotated``
    binder = Binder((AnswerResolver(),))
    step = compile_filter(FilterObject(KwargsMagic().text == "hello"), mode, binder=binder)
    assert await step.run(SimpleNamespace(text="hello"), {"a": 1}) is True
    assert not binder.claimed


@pytest.mark.parametrize(
    "callback",
    [F.text == "hello", KwargsMagic().text == "hello", inline(KwargsMagic().text == "hello")],
    ids=["plain", "subclass", "subclass-inline"],
)
async def test_magic_nested_call_passes_the_event_only(callback):
    # ``FilterObject.call``: the and_f / or_f / invert_f path
    filter_ = FilterObject(callback)
    assert await filter_.call(SimpleNamespace(text="hello"), value="other", a=1) is True


def test_as_operation_is_slotted():
    assert not hasattr(AsFilterResultOperation("x"), "__dict__")


class MyCallback(CallbackData, prefix="e08"):
    item: int


class TestOtherResolveSites:
    """Call sites that use ``.resolve`` directly keep their results on magic-filter 2.x."""

    def test_command_magic(self):
        command = CommandObject(prefix="/", command="start", args="42")
        result = Command("start", magic=F.args.cast(int).as_("number")).do_magic(command)
        assert result.magic_result == {"number": 42}

    async def test_magic_data(self):
        assert (
            await MagicData(F.event.text == "hi")(SimpleNamespace(text="hi"), config={"a": 1})
            is True
        )
        assert await MagicData(F.config["a"].as_("a"))(SimpleNamespace(), config={"a": 1}) == {
            "a": 1
        }

    def test_check_flags(self):
        handler = HandlerObject(lambda event: None, flags={"rate": 5})
        assert check_flags(handler, F.rate > 3) is True
        assert check_flags(handler, F.missing) is None

    async def test_callback_data_filter(self):
        query = CallbackQuery(
            id="1",
            from_user=User(id=1, is_bot=False, first_name="A"),
            chat_instance="c",
            data=MyCallback(item=7).pack(),
        )
        assert await MyCallback.filter(F.item == 7)(query) == {"callback_data": MyCallback(item=7)}
        assert await MyCallback.filter(F.item == 8)(query) is False

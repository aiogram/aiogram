import asyncio
import threading
from unittest.mock import patch

import pytest
from magic_filter import F as A

from aiogram import F, flags
from aiogram.dispatcher.event.handler import CallableObject, FilterObject, HandlerObject
from aiogram.filters import Filter, and_f, blocking, invert_f
from aiogram.filters._blocking import Blocking
from aiogram.handlers import BaseHandler
from aiogram.utils.warnings import Recommendation


def sync_filter(value: int) -> bool:
    return value == 42


async def async_filter(value: int) -> bool:  # pragma: no cover
    return True


class AsyncCallable:
    async def __call__(self, value: int) -> bool:  # pragma: no cover
        return True


class SyncCallFilter(Filter):
    def __call__(self, value: int) -> bool:  # type: ignore[override]  # pragma: no cover
        return True


class ClassHandler(BaseHandler):
    async def handle(self) -> None:  # pragma: no cover
        pass


class AlwaysFilter(Filter):
    async def __call__(self, value: int) -> bool:  # pragma: no cover
        return True


def to_thread_spy():
    return patch("asyncio.to_thread", wraps=asyncio.to_thread)


class TestMagicFilterInline:
    async def test_magic_filter_runs_on_loop(self):
        loop_thread = threading.get_ident()
        seen = []

        def probe(value):
            seen.append(threading.get_ident())
            return value == 42

        filter_obj = FilterObject(F.func(probe))
        assert filter_obj.inline
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_not_called()
        assert seen == [loop_thread]

    async def test_plain_magic_filter_runs_on_loop_and_warns(self):
        with pytest.warns(Recommendation):
            filter_obj = FilterObject(A == 42)
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_not_called()

    async def test_sync_user_filter_keeps_thread(self):
        filter_obj = FilterObject(sync_filter)
        assert not filter_obj.inline
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_called_once()

    async def test_inline_magic_filter_in_handler_check(self):
        handler = HandlerObject(lambda value: value, [FilterObject(F.as_("answer"))])
        with to_thread_spy() as spy:
            assert await handler.check(42) == (True, {"answer": 42})
        spy.assert_not_called()


class TestBlocking:
    async def test_blocking_magic_filter_uses_thread(self):
        filter_obj = FilterObject(blocking(F.func(sync_filter)))
        assert not filter_obj.inline
        assert filter_obj.magic is not None
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_called_once()

    async def test_blocking_plain_magic_filter_warns(self):
        with pytest.warns(Recommendation):
            filter_obj = FilterObject(blocking(A == 42))
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_called_once()

    async def test_blocking_sync_filter_uses_thread(self):
        filter_obj = FilterObject(blocking(sync_filter))
        assert filter_obj.callback is sync_filter
        with to_thread_spy() as spy:
            assert await filter_obj.call(42) is True
        spy.assert_called_once()

    async def test_blocking_in_logic_filters(self):
        with to_thread_spy() as spy:
            assert await FilterObject(and_f(blocking(F == 42), F > 0)).call(42) is True
            assert await FilterObject(invert_f(blocking(F == 1))).call(42) is True
        assert spy.call_count == 2

    async def test_blocking_sync_handler_keeps_signature(self):
        def handler(value, foo):
            return value, foo

        handler_obj = HandlerObject(blocking(handler))
        assert handler_obj.callback is handler
        assert handler_obj.params == {"value", "foo"}
        assert not handler_obj.awaitable
        assert await handler_obj.call(42, foo=1, bar=2) == (42, 1)

    def test_flags_above_blocking_reach_handler(self):
        @flags.chat_action("typing")
        @blocking
        def handler(value):  # pragma: no cover
            return value

        handler_obj = HandlerObject(handler)
        assert handler_obj.flags == {"chat_action": "typing"}

    def test_flags_below_blocking_reach_handler(self):
        @blocking
        @flags.chat_action("typing")
        def handler(value):  # pragma: no cover
            return value

        assert HandlerObject(handler).flags == {"chat_action": "typing"}

    def test_callable_object_unwraps(self):
        assert CallableObject(blocking(sync_filter)).callback is sync_filter

    def test_wrapper_is_callable(self):
        wrapped = blocking(sync_filter)
        assert isinstance(wrapped, Blocking)
        assert wrapped(42) is True
        assert repr(wrapped) == f"blocking({sync_filter!r})"

    def test_double_wrap(self):
        wrapped = blocking(sync_filter)
        assert blocking(wrapped) is wrapped

    @pytest.mark.parametrize(
        "callback,name",
        [
            [async_filter, "async_filter"],
            [AsyncCallable(), "AsyncCallable"],
            [AlwaysFilter(), "AlwaysFilter"],
            [SyncCallFilter(), "SyncCallFilter"],
            [ClassHandler, "ClassHandler"],
        ],
    )
    def test_async_callable_rejected(self, callback, name):
        with pytest.raises(TypeError, match=f"blocking\\(\\) expects a sync callable.*{name}"):
            blocking(callback)

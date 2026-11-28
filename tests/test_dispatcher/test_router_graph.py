"""Router graph (D56, D90): several parents, the diamond check, router flags (D57)."""

import asyncio
import datetime
import gc
import weakref
from typing import Any

import pytest

from aiogram import Dispatcher, Router, flags
from aiogram.dispatcher.event.handler import HandlerObject
from aiogram.dispatcher.flags import get_flag
from aiogram.filters import Command
from aiogram.test import detach_router
from aiogram.types import Chat, Message, Update, User
from tests.mocked_bot import MockedBot


def update(text: str = "hello") -> Update:
    return Update(
        update_id=1,
        message=Message(
            message_id=1,
            date=datetime.datetime.now(),
            chat=Chat(id=42, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Test"),
            text=text,
        ),
    )


def diamond() -> tuple[Dispatcher, Router]:
    dp, a, b = Dispatcher(name="dp"), Router(name="a"), Router(name="b")
    shared = Router(name="shared")
    dp.include_routers(a, b)
    a.include_router(shared)
    b.include_router(shared)
    return dp, shared


DIAMOND = (
    r"'shared'.* reachable through two paths in .*'dp'.*: dp > a > shared and dp > b > shared"
)


class TestInclude:
    def test_a_router_may_have_several_parents(self):
        shared, first, second = Router(), Router(), Router()
        first.include_router(shared)
        second.include_router(shared)

        assert shared.parent_routers == (first, second)
        assert first.sub_routers == second.sub_routers == [shared]

    def test_parent_router_with_one_parent(self):
        parent, child = Router(), Router()
        assert child.parent_router is None
        assert child.parent_routers == ()
        parent.include_router(child)
        assert child.parent_router is parent

    def test_parent_router_with_several_parents_raises(self):
        shared, first, second = Router(name="shared"), Router(name="r1"), Router(name="r2")
        first.include_router(shared)
        shared.parent_router = second  # the setter adds a parent

        with pytest.raises(
            RuntimeError, match=r"several parent routers.*'r1'.*'r2'.*parent_routers"
        ):
            _ = shared.parent_router
        with pytest.raises(RuntimeError, match="parent_routers"):
            tuple(shared.chain_head)

    def test_same_child_twice_under_one_parent_raises(self):
        parent, child = Router(), Router()
        parent.include_router(child)
        with pytest.raises(RuntimeError, match="Router is already attached"):
            parent.include_router(child)
        assert parent.sub_routers == [child]
        assert child.parent_routers == (parent,)

    def test_self_inclusion_raises(self):
        router = Router()
        with pytest.raises(RuntimeError, match="Self-referencing routers is not allowed"):
            router.include_router(router)

    def test_cycle_through_another_parent_raises(self):
        # The cycle check walks the child's whole subtree, not one parent chain
        top, other, child, leaf = Router(), Router(), Router(), Router()
        top.include_router(child)
        other.include_router(child)
        child.include_router(leaf)
        with pytest.raises(RuntimeError, match="Circular referencing of Router is not allowed"):
            leaf.include_router(other)
        assert other.parent_routers == ()

    def test_dispatcher_cannot_be_included(self):
        with pytest.raises(RuntimeError, match="Dispatcher can not be attached"):
            Router().include_router(Dispatcher())
        assert Dispatcher().parent_routers == ()

    def test_a_router_does_not_keep_its_parents_alive(self):
        shared = Router()
        old = Dispatcher()
        old.include_router(shared)
        ref = weakref.ref(old)
        del old
        gc.collect()
        assert ref() is None
        assert shared.parent_routers == ()

        new = Dispatcher()
        new.include_router(shared)
        assert shared.parent_router is new

    def test_detach_router_is_a_no_op(self):
        dp, router = Dispatcher(), Router()
        dp.include_router(router)
        assert detach_router(router) is router
        assert router.parent_routers == (dp,)


class TestDiamond:
    def test_include_router_does_not_raise(self):
        dp, shared = diamond()
        assert len(shared.parent_routers) == 2

    async def test_feed_update_raises_with_both_paths(self, bot: MockedBot):
        dp, shared = diamond()
        shared.message.register(lambda m: "never")
        with pytest.raises(RuntimeError, match=DIAMOND):
            await dp.feed_update(bot, update())

    async def test_raises_without_any_handler(self, bot: MockedBot):
        dp, _ = diamond()
        with pytest.raises(RuntimeError, match=DIAMOND):
            await dp.feed_update(bot, update())

    async def test_start_polling_raises_before_startup(self, bot: MockedBot):
        dp, _ = diamond()
        started = []
        dp.startup.register(lambda: started.append(True))
        with pytest.raises(RuntimeError, match=DIAMOND):
            await dp.start_polling(bot, handle_signals=False)
        assert started == []

    async def test_start_polling_raises_on_a_diamond_made_at_startup(self, bot: MockedBot):
        dp, a, b, shared = Dispatcher(name="dp"), Router(name="a"), Router(name="b"), Router()
        dp.include_routers(a, b)
        a.include_router(shared)
        stopped = []
        dp.startup.register(lambda: b.include_router(shared))
        dp.shutdown.register(lambda: stopped.append(True))
        # The timeout guards against polling starting (it would loop forever)
        with pytest.raises(RuntimeError, match="reachable through two paths"):
            async with asyncio.timeout(5):
                await dp.start_polling(bot, handle_signals=False, close_bot_session=False)
        assert stopped == [True]

    async def test_emit_startup_raises_before_callbacks(self):
        # setup_application (webhook) calls it too
        dp, shared = diamond()
        started = []
        shared.startup.register(lambda: started.append(True))
        with pytest.raises(RuntimeError, match=DIAMOND):
            await dp.emit_startup()
        assert started == []

    async def test_propagate_event_raises(self):
        dp, _ = diamond()
        with pytest.raises(RuntimeError, match=DIAMOND):
            await dp.propagate_event("message", update().message)

    async def test_deeper_reuse_is_still_a_diamond(self, bot: MockedBot):
        dp, a, b, shared = (
            Dispatcher(name="dp"),
            Router(name="a"),
            Router(name="b"),
            Router(name="s"),
        )
        dp.include_routers(a, b)
        a.include_router(b)
        b.include_router(shared)
        with pytest.raises(RuntimeError, match="dp > a > b and dp > b"):
            await dp.feed_update(bot, update())


class TestSharedAcrossDispatchers:
    async def test_each_dispatcher_routes_with_its_own_middlewares_and_flags(self, bot: MockedBot):
        shared = Router(name="shared")
        seen: list[tuple[str, Any]] = []

        @shared.message()
        async def handler(message: Message, handler: HandlerObject, tag: str) -> str:
            seen.append((tag, handler.flags))
            return tag

        dispatchers = []
        for tag, rate in (("one", 1), ("two", 2)):
            dp = Dispatcher(name=tag, flags={"rate": rate, "only_" + tag: True})

            async def middleware(h, event, data, tag=tag):
                data["tag"] = tag
                return await h(event, data)

            dp.message.middleware(middleware)
            dp.include_router(shared)
            dispatchers.append(dp)

        assert [await dp.feed_update(bot, update()) for dp in dispatchers] == ["one", "two"]
        assert seen == [
            ("one", {"rate": 1, "only_one": True}),
            ("two", {"rate": 2, "only_two": True}),
        ]

    async def test_inner_middlewares_follow_the_path_from_the_other_parent(self, bot: MockedBot):
        # A router outside the dispatcher must not lend its inner middlewares
        shared, outside, dp = Router(), Router(), Dispatcher()
        outside.include_router(shared)
        dp.include_router(shared)
        calls = []

        async def middleware(h, event, data):
            calls.append("outside")
            return await h(event, data)

        outside.message.middleware(middleware)
        shared.message.register(lambda m: "ok")

        assert await dp.feed_update(bot, update()) == "ok"
        assert calls == []


class TestFlags:
    async def test_merge_order_nearest_wins(self, bot: MockedBot):
        dp = Dispatcher(flags={"a": "dp", "b": "dp", "c": "dp", "d": "dp"})
        outer = Router(flags={"b": "outer", "c": "outer", "d": "outer"})
        inner = Router(flags={"c": "inner", "d": "inner"})
        dp.include_router(outer)
        outer.include_router(inner)
        got = {}

        @inner.message(flags={"d": "handler"})
        async def handler(message: Message, handler: HandlerObject) -> None:
            got.update(handler.flags)

        await dp.feed_update(bot, update())
        assert got == {"a": "dp", "b": "outer", "c": "inner", "d": "handler"}

    async def test_conflicting_values_per_path(self, bot: MockedBot):
        shared = Router(name="shared")
        slow, fast = (
            Router(name="slow", flags={"rate": 10}),
            Router(name="fast", flags={"rate": 1}),
        )
        slow.include_router(shared)
        fast.include_router(shared)
        dp_slow, dp_fast = Dispatcher(), Dispatcher()
        dp_slow.include_router(slow)
        dp_fast.include_router(fast)
        shared.message.register(lambda m, handler: get_flag(handler, "rate"))

        assert await dp_slow.feed_update(bot, update()) == 10
        assert await dp_fast.feed_update(bot, update()) == 1

    async def test_decorator_and_filter_flags_win_over_router_flags(self, bot: MockedBot):
        dp = Dispatcher(flags={"chat_action": "router", "commands": "router"})
        got = {}

        @dp.message(Command("start"))
        @flags.chat_action("typing")
        async def handler(message: Message, handler: HandlerObject) -> None:
            got.update(handler.flags)

        await dp.feed_update(bot, update("/start"))
        assert got["chat_action"] == "typing"
        assert [c.commands for c in got["commands"]] == [("start",)]

    async def test_handler_is_a_copy_of_the_registered_object(self, bot: MockedBot):
        dp = Dispatcher(flags={"router": True})
        got = []
        dp.message.register(lambda m, handler: got.append(handler), flags={"own": True})
        registered = dp.message.handlers[0]

        await dp.feed_update(bot, update())
        (handler,) = got
        assert isinstance(handler, HandlerObject)
        assert handler is not registered
        assert handler.callback is registered.callback
        assert handler.flags == {"router": True, "own": True}
        assert registered.flags == {"own": True}

    async def test_router_flags_changes_apply_on_the_next_update(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(lambda m, handler: get_flag(handler, "x"))
        assert await dp.feed_update(bot, update()) is None
        dp.flags["x"] = 1
        assert await dp.feed_update(bot, update()) == 1

    async def test_dispatcher_flags_are_not_workflow_data(self, bot: MockedBot):
        dp = Dispatcher(flags={"x": 1}, other=2)
        assert dp.workflow_data == {"other": 2}
        dp.message.register(lambda m, **kw: "flags" in kw)
        assert await dp.feed_update(bot, update()) is False

    async def test_error_handlers_get_merged_flags(self, bot: MockedBot):
        dp = Dispatcher(flags={"x": 1})

        @dp.message()
        async def boom(message: Message) -> None:
            raise ValueError

        dp.errors.register(lambda event, handler: get_flag(handler, "x"))
        assert await dp.feed_update(bot, update()) == 1

"""E-06: the middleware context protocol, anchors (D39), per-handler middlewares (D40), D38."""

import asyncio
import warnings
from typing import Any

import pytest

from aiogram import Dispatcher, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.dispatcher.flags import get_flag
from aiogram.dispatcher.middlewares.base import BaseMiddleware, MiddlewareContext
from aiogram.dispatcher.middlewares.error import ErrorsMiddleware
from aiogram.dispatcher.middlewares.manager import MiddlewareManager
from aiogram.dispatcher.middlewares.user_context import UserContextMiddleware
from aiogram.filters import Command
from aiogram.fsm.middleware import FSMContextMiddleware
from aiogram.types import Chat, Message, Update, User
from tests.mocked_bot import MockedBot


def message_update(text: str = "/start", update_id: int = 1) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=1,
            date=0,
            chat=Chat(id=42, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Test"),
            text=text,
        ),
    )


class Log(BaseMiddleware):
    def __init__(self, log: list[str], name: str) -> None:
        self.log = log
        self.name = name

    async def __call__(self, ctx: MiddlewareContext) -> Any:
        self.log.append(self.name)
        return await ctx.next()


class BanCheck(Log):
    pass


def legacy(log: list[str], name: str) -> Any:
    async def middleware(handler, event, data):
        log.append(name)
        return await handler(event, data)

    middleware.__qualname__ = name
    return middleware


class Spy(Log):
    """Records the built-ins' data keys at the point it runs."""

    async def __call__(self, ctx: MiddlewareContext) -> Any:
        self.log.append(f"{self.name}:{'state' in ctx.data}:{'event_context' in ctx.data}")
        return await ctx.next()


class TestContext:
    async def test_terminal_gets_event_and_data(self):
        async def terminal(event, data):
            return event, data

        ctx = MiddlewareContext(1, {"a": 1}, terminal)
        assert await ctx.next() == (1, {"a": 1})

    async def test_next_twice_runs_the_rest_twice(self):
        calls: list[str] = []

        async def twice(ctx):
            first = await ctx.next()
            second = await ctx.next()
            return first, second

        async def inner(ctx):
            calls.append("inner")
            return await ctx.next()

        async def terminal(event, data):
            calls.append("terminal")
            return len(calls)

        ctx = MiddlewareContext(None, {}, terminal, (twice, inner))
        assert await ctx.next() == (2, 4)
        assert calls == ["inner", "terminal", "inner", "terminal"]

    async def test_short_circuit(self):
        async def stop(ctx):
            return "stopped"

        async def terminal(event, data):  # pragma: no cover - must not run
            raise AssertionError

        assert await MiddlewareContext(None, {}, terminal, (stop,)).next() == "stopped"

    async def test_replace_event_and_data(self):
        async def replace(ctx):
            ctx.event = "new"
            ctx.data = {"replaced": True}
            return await ctx.next()

        async def check(ctx):
            assert ctx.event == "new"
            return await ctx.next()

        async def terminal(event, data):
            return event, data

        ctx = MiddlewareContext("old", {}, terminal, (replace, check))
        assert await ctx.next() == ("new", {"replaced": True})
        assert ctx.event == "new"  # stays for the rest of the invocation

    async def test_call_a_middleware_directly(self):
        log: list[str] = []

        async def handler(event, data):
            return data["x"]

        assert await Log(log, "a")(MiddlewareContext(None, {"x": 1}, handler)) == 1
        assert log == ["a"]


class TestManager:
    def test_registration_forms_and_order(self):
        manager = MiddlewareManager()
        first, second, third, fourth = (Log([], name) for name in "abcd")
        assert manager.register(first) is first
        assert manager(second) is second
        assert manager()(third) is third
        assert manager(before=Log)(fourth) is fourth
        assert list(manager) == [fourth, first, second, third]
        assert manager[0] is fourth
        assert manager[1:] == [first, second, third]
        assert len(manager) == 4
        assert manager.chain == (fourth, first, second, third)

    def test_unregister(self):
        manager = MiddlewareManager(label="r.message inner")
        middleware = Log([], "a")
        manager.register(middleware)
        assert manager.chain == (middleware,)
        manager.unregister(middleware)
        assert manager.chain == ()
        with pytest.raises(ValueError, match="Log is not registered on r.message inner"):
            manager.unregister(middleware)

    @pytest.mark.parametrize("middleware", [print, object()])
    def test_wrong_signature(self, middleware):
        with pytest.raises(TypeError, match="functools.wraps"):
            MiddlewareManager().register(middleware)

    def test_wrong_signature_function(self):
        async def two(ctx, extra):
            pass

        async def star(*args):
            pass

        for middleware in (two, star):
            with pytest.raises(TypeError, match="must take one positional argument"):
                MiddlewareManager().register(middleware)


class TestAnchors:
    async def test_before_fsm_runs_before_fsm(self, bot: MockedBot):
        """Acceptance: a middleware registered after the built-ins, anchored before FSM."""
        log: list[str] = []
        dp = Dispatcher()
        dp.update.outer_middleware(Spy(log, "ban"), before=FSMContextMiddleware)
        dp.update.outer_middleware(Spy(log, "last"))

        @dp.message()
        async def handler(message: Message) -> str:
            return "ok"

        assert [type(m) for m in dp.update.outer_middleware] == [
            ErrorsMiddleware,
            UserContextMiddleware,
            Spy,
            FSMContextMiddleware,
            Spy,
        ]
        assert await dp.feed_update(bot, message_update()) == "ok"
        # user context ran before it, FSM did not
        assert log == ["ban:False:True", "last:True:True"]

    async def test_after_builtin(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()
        # FSM registered last: "a" moves inside it, and "user" keeps its place after "a"
        first = dp.update.outer_middleware(Spy(log, "a"), after=FSMContextMiddleware)
        dp.update.outer_middleware.unregister(dp.fsm)
        user = dp.update.outer_middleware(Log(log, "user"))
        dp.update.outer_middleware(dp.fsm)

        @dp.message()
        async def handler(message: Message) -> None:
            pass

        await dp.feed_update(bot, message_update())
        assert list(dp.update.outer_middleware)[2:] == [dp.fsm, first, user]
        assert log == ["a:True:True", "user"]

    async def test_instance_and_class_anchors_on_inner(self, bot: MockedBot):
        log: list[str] = []
        router = Router()
        first = Log(log, "first")
        router.message.middleware(Log(log, "x"), after=first)
        router.message.middleware(first)
        router.message.middleware(BanCheck(log, "ban"))
        router.message.middleware(Log(log, "y"), before=BanCheck)

        @router.message()
        async def handler(message: Message) -> None:
            log.append("handler")

        dp = Dispatcher()
        dp.include_router(router)
        await dp.feed_update(bot, message_update())
        assert log == ["first", "x", "y", "ban", "handler"]

    async def test_anchors_do_not_cross_managers(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.outer_middleware(BanCheck([], "ban"))
        dp.message.middleware(Log([], "a"), before=BanCheck)  # inner: no BanCheck there

        @dp.message()
        async def handler(message: Message) -> None:
            pass

        with pytest.raises(ValueError, match="message inner is anchored before=BanCheck"):
            await dp.feed_update(bot, message_update())

    async def test_missing_anchor(self, bot: MockedBot):
        dp = Dispatcher(disable_fsm=True, name="dp")
        dp.update.outer_middleware(BanCheck([], "ban"), before=FSMContextMiddleware)
        with pytest.raises(
            ValueError,
            match=r"^middleware BanCheck on dp\.update outer is anchored "
            r"before=FSMContextMiddleware, which is not registered$",
        ):
            await dp.feed_update(bot, message_update())
        with pytest.raises(ValueError, match="FSMContextMiddleware"):
            await dp.emit_startup(bot=bot)

    async def test_cycle(self, bot: MockedBot):
        dp = Dispatcher(name="dp")
        dp.message.middleware(Log([], "a"), after=BanCheck)
        dp.message.middleware(BanCheck([], "ban"), after=Log)

        @dp.message()
        async def handler(message: Message) -> None:
            pass

        with pytest.raises(
            ValueError, match=r"middleware anchors on dp\.message inner form a cycle: .* -> "
        ):
            await dp.feed_update(bot, message_update())

    async def test_startup_checks_routers(self, bot: MockedBot):
        dp = Dispatcher()
        router = Router(name="child")
        router.callback_query.outer_middleware(Log([], "a"), before=BanCheck)
        dp.include_router(router)
        with pytest.raises(ValueError, match="on child.callback_query outer"):
            await dp.emit_startup(bot=bot)

    async def test_default_order_is_registration_order(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()
        router = Router()
        dp.include_router(router)
        for name in "abc":
            dp.update.outer_middleware(Log(log, f"update.{name}"))
            router.message.outer_middleware(Log(log, f"outer.{name}"))
            router.message.middleware(Log(log, f"inner.{name}"))

        @router.message()
        async def handler(message: Message) -> None:
            log.append("handler")

        await dp.feed_update(bot, message_update())
        assert log == [
            *(f"update.{n}" for n in "abc"),
            *(f"outer.{n}" for n in "abc"),
            *(f"inner.{n}" for n in "abc"),
            "handler",
        ]


class TestOuterChain:
    async def test_next_twice_runs_the_rest_twice(self, bot: MockedBot):
        """Acceptance: an outer middleware calling next() twice runs the rest of the chain twice."""
        log: list[str] = []
        dp = Dispatcher()

        @dp.message.outer_middleware()
        async def twice(ctx: MiddlewareContext) -> Any:
            await ctx.next()
            return await ctx.next()

        dp.message.outer_middleware(Log(log, "outer"))
        dp.message.middleware(Log(log, "inner"))

        @dp.message()
        async def handler(message: Message) -> int:
            log.append("handler")
            return len(log)

        assert await dp.feed_update(bot, message_update()) == 6
        assert log == ["outer", "inner", "handler"] * 2

    async def test_short_circuit(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()

        @dp.message.outer_middleware()
        async def stop(ctx: MiddlewareContext) -> Any:
            return "stopped"

        dp.message.middleware(Log(log, "inner"))

        @dp.message()
        async def handler(message: Message) -> None:  # pragma: no cover - must not run
            log.append("handler")

        assert await dp.feed_update(bot, message_update()) == "stopped"
        assert log == []


class TestPerHandler:
    async def test_innermost_and_only_when_filters_pass(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()
        parent = Router()
        child = Router()
        dp.include_router(parent)
        parent.include_router(child)
        parent.message.middleware(Log(log, "parent.inner"))
        child.message.middleware(Log(log, "child.inner"))

        @child.message(Command("other"), middlewares=[Log(log, "never")])
        async def other(message: Message) -> None:  # pragma: no cover - filters fail
            log.append("other")

        @child.message(Command("start"), middlewares=[Log(log, "own.1"), Log(log, "own.2")])
        async def start(message: Message) -> None:
            log.append("start")

        await dp.feed_update(bot, message_update("/start"))
        assert log == ["parent.inner", "child.inner", "own.1", "own.2", "start"]
        log.clear()
        await dp.feed_update(bot, message_update("/start", update_id=2))
        assert log.count("own.1") == 1  # exactly once per matched call

    async def test_register_form_and_skip(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()

        async def skipping(message: Message) -> None:
            log.append("skipping")
            raise SkipHandler

        async def final(message: Message) -> str:
            return "final"

        dp.message.register(skipping, middlewares=[Log(log, "a")])
        dp.message.register(final, middlewares=[Log(log, "b")])
        assert await dp.feed_update(bot, message_update()) == "final"
        assert log == ["a", "skipping", "b"]

    async def test_flags_reach_per_handler_middleware(self, bot: MockedBot):
        seen: list[Any] = []
        dp = Dispatcher()

        async def read_flag(ctx: MiddlewareContext) -> Any:
            seen.append(get_flag(ctx.data, "rate"))
            return await ctx.next()

        @dp.message(middlewares=[read_flag], flags={"rate": 2})
        async def handler(message: Message) -> None:
            pass

        await dp.feed_update(bot, message_update())
        assert seen == [2]

    async def test_trigger_runs_per_handler_middlewares(self):
        log: list[str] = []
        router = Router()

        @router.message(F.text, middlewares=[Log(log, "own")])
        async def handler(message: Message) -> str:
            return "ok"

        assert await router.message.trigger(message_update().message) == "ok"
        assert log == ["own"]


class TestD38:
    async def test_skipped_candidate_writes_stay_visible(self, bot: MockedBot):
        """D38: a skipped handler's filter results and inner-middleware writes reach the next."""
        dp = Dispatcher()
        seen: list[dict[str, Any]] = []

        @dp.message.middleware()
        async def counter(ctx: MiddlewareContext) -> Any:
            ctx.data["inner_calls"] = ctx.data.get("inner_calls", 0) + 1
            return await ctx.next()

        @dp.message(lambda message: {"from_filter": True})
        async def skipping(message: Message) -> None:
            raise SkipHandler

        @dp.message()
        async def final(message: Message, **data: Any) -> None:
            seen.append(data)

        await dp.feed_update(bot, message_update())
        assert seen[0]["from_filter"] is True
        assert seen[0]["inner_calls"] == 2


class TestLegacy:
    async def test_runs_with_one_warning(self, bot: MockedBot):
        log: list[str] = []
        dp = Dispatcher()
        with pytest.warns(DeprecationWarning, match=r"^AG4072: middleware legacy_outer takes"):
            dp.message.outer_middleware(legacy(log, "legacy_outer"))
        with pytest.warns(DeprecationWarning, match="AG4072") as record:
            dp.message.middleware(legacy(log, "legacy_inner"))
        assert len(record) == 1

        @dp.message()
        async def handler(message: Message) -> str:
            log.append("handler")
            return "ok"

        with warnings.catch_warnings():
            warnings.simplefilter("error")  # nothing more at run time
            assert await dp.feed_update(bot, message_update()) == "ok"
        assert log == ["legacy_outer", "legacy_inner", "handler"]

    def test_warning_points_at_the_caller(self):
        router = Router()

        def m():
            return legacy([], "m")

        with pytest.warns(DeprecationWarning) as record:
            router.message.outer_middleware(m())
            router.message.middleware(m())
            router.message.middleware.register(m())
            router.message.middleware(before=None)(m())
            router.message.register(lambda message: None, middlewares=[m()])

            @router.message(middlewares=[m()])
            async def handler(message: Message) -> None:  # pragma: no cover
                pass

        assert len(record) == 6
        assert {item.filename for item in record} == {__file__}

    async def test_handler_twice_concurrently_and_replaced(self, bot: MockedBot):
        log: list[Any] = []
        dp = Dispatcher()

        async def twice(handler, event, data):
            first, second = await asyncio.gather(
                handler(event, data),
                handler(event, {**data, "replaced": True}),
            )
            third = await handler(event.model_copy(update={"text": "/other"}), data)
            return first, second, third

        with pytest.warns(DeprecationWarning):
            dp.message.outer_middleware(twice)
        dp.message.middleware(Log(log, "inner"))

        @dp.message()
        async def handler(message: Message, replaced: bool = False) -> Any:
            await asyncio.sleep(0)
            return message.text, replaced

        result = await dp.feed_update(bot, message_update())
        assert result == (("/start", False), ("/start", True), ("/other", False))
        assert log == ["inner"] * 3

    async def test_short_circuit(self, bot: MockedBot):
        dp = Dispatcher()

        async def stop(handler, event, data):
            return None

        with pytest.warns(DeprecationWarning):
            dp.message.outer_middleware(stop)

        @dp.message()
        async def handler(message: Message) -> None:  # pragma: no cover - must not run
            raise AssertionError

        assert await dp.feed_update(bot, message_update()) is None


class TestLegacyBackground:
    async def test_handler_called_after_the_middleware_returned(self, bot: MockedBot):
        """A 3.x handler(...) awaited in a task after the middleware returns continues downstream."""
        log: list[str] = []
        tasks: list[asyncio.Task[Any]] = []
        dp = Dispatcher()

        async def background(handler, event, data):
            log.append("background")
            tasks.append(asyncio.create_task(handler(event, data)))

        with pytest.warns(DeprecationWarning):
            dp.message.outer_middleware(background)
        dp.message.middleware(Log(log, "inner"))

        @dp.message()
        async def handler(message: Message) -> None:
            log.append("handler")

        await dp.feed_update(bot, message_update())
        await asyncio.gather(*tasks)
        assert log == ["background", "inner", "handler"]


class TestReviewFixes:
    async def test_next_deferred_to_a_task_continues_downstream(self):
        log: list[str] = []
        tasks: list[asyncio.Task[Any]] = []

        async def defer(ctx):
            log.append("defer")
            tasks.append(asyncio.create_task(ctx.next()))

        async def terminal(event, data):
            log.append("terminal")

        await MiddlewareContext(None, {}, terminal, (defer,)).next()
        await asyncio.gather(*tasks)
        assert log == ["defer", "terminal"]

    def test_bound_method_anchor(self):
        class Holder:
            async def middleware(self, ctx):
                return await ctx.next()

        holder = Holder()
        manager = MiddlewareManager()
        manager.register(holder.middleware)
        other = Log([], "other")
        manager.register(other, before=holder.middleware)
        assert list(manager) == [other, holder.middleware]

    async def test_errors_middleware_reports_the_update_scope(self, bot: MockedBot):
        dp = Dispatcher()
        seen: list[Any] = []

        @dp.update.outer_middleware()
        async def replace(ctx: MiddlewareContext) -> Any:
            ctx.event = ctx.event.model_copy(update={"update_id": 999})
            ctx.data = {**ctx.data, "replaced": True}
            return await ctx.next()

        original = message_update()

        @dp.message()
        async def handler(message: Message) -> None:
            raise RuntimeError

        @dp.errors()
        async def on_error(event: Any, **data: Any) -> bool:
            seen.append((event.update.update_id, "replaced" in data))
            return True

        assert await dp.feed_update(bot, original) is True
        assert seen == [(1, False)]

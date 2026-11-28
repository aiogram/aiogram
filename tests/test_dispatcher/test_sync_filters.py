import threading
import warnings

import pytest

from aiogram import Dispatcher, F, Router
from aiogram.filters import Filter, SyncFilterMode, blocking, inline
from tests.mocked_bot import MockedBot
from tests.test_dispatcher.test_table import update


def make_probe():
    seen: list[int] = []

    def probe(event) -> bool:
        seen.append(threading.get_ident())
        return True

    return probe, seen


async def handler(event) -> str:
    return "ok"


async def run(dp: Dispatcher, bot: MockedBot, count: int = 1) -> None:
    for _ in range(count):
        assert await dp.feed_update(bot, update()) == "ok"


class TestExecutionKind:
    async def test_default_runs_on_the_loop(self, bot: MockedBot):
        probe, seen = make_probe()
        dp = Dispatcher()
        dp.message.register(handler, probe)
        await run(dp, bot)
        assert seen == [threading.get_ident()]

    @pytest.mark.parametrize("mode", [SyncFilterMode.THREAD, "thread"])
    async def test_thread_mode(self, bot: MockedBot, mode):
        probe, seen = make_probe()
        dp = Dispatcher(sync_filters=mode)
        dp.message.register(handler, probe)
        await run(dp, bot)
        assert dp.sync_filters is SyncFilterMode.THREAD
        assert seen and seen[0] != threading.get_ident()

    async def test_blocking_threads_under_inline(self, bot: MockedBot):
        probe, seen = make_probe()
        dp = Dispatcher()
        dp.message.register(handler, blocking(probe))
        await run(dp, bot)
        assert seen[0] != threading.get_ident()

    async def test_inline_stays_on_loop_under_thread(self, bot: MockedBot):
        probe, seen = make_probe()
        dp = Dispatcher(sync_filters="thread")
        dp.message.register(handler, inline(probe))
        await run(dp, bot)
        assert seen == [threading.get_ident()]

    async def test_marked_sync_filter_instance_and_root_filter(self, bot: MockedBot):
        seen: list[int] = []

        class Sync(Filter):
            def __call__(self, event) -> bool:  # type: ignore[override]
                seen.append(threading.get_ident())
                return True

        dp = Dispatcher(sync_filters="thread")
        dp.message.filter(inline(Sync()))
        dp.message.register(handler)
        await run(dp, bot)
        assert seen == [threading.get_ident()]

    async def test_magic_filter_follows_the_mode(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(handler, F.text == "hello")
        dp2 = Dispatcher()
        dp2.message.register(handler, blocking(F.text == "hello"))
        await run(dp, bot)
        await run(dp2, bot)

    async def test_shared_router_behaves_per_dispatcher(self, bot: MockedBot):
        probe, seen = make_probe()
        router = Router()
        router.message.register(handler, probe)
        inline_dp, thread_dp = Dispatcher(), Dispatcher(sync_filters="thread")
        inline_dp.include_router(router)
        await run(inline_dp, bot)
        router._parent_router = None  # a router has one parent: move it to the other dispatcher
        thread_dp.include_router(router)
        await run(thread_dp, bot)
        assert seen[0] == threading.get_ident()
        assert seen[1] != threading.get_ident()

    def test_bad_mode(self):
        with pytest.raises(ValueError, match="process"):
            Dispatcher(sync_filters="process")


class TestMarkers:
    @pytest.mark.parametrize("marker", [inline, blocking])
    def test_async_callable_raises_at_wrap_time(self, marker):
        async def fn(event) -> bool:
            return True

        class AsyncFilter(Filter):
            async def __call__(self, event) -> bool:
                return True

        for target in (fn, AsyncFilter()):
            with pytest.raises(TypeError, match="async"):
                marker(target)

    def test_remarking_replaces_the_marker(self, bot: MockedBot):
        probe, _ = make_probe()
        assert repr(blocking(inline(probe))).startswith("thread(")

    def test_direct_call_and_import_path(self):
        from aiogram.filters import blocking as imported

        assert imported is blocking
        assert inline(lambda x: x + 1)(1) == 2


class TestOverwriteWarning:
    async def test_once_per_filter_and_key(self, bot: MockedBot):
        dp = Dispatcher(db="workflow")
        dp.message.register(handler, lambda event: {"db": 1, "fresh": 2})
        with pytest.warns(RuntimeWarning, match="'db'") as record:
            await run(dp, bot, 1000)
        assert len(record) == 1

    async def test_no_warning_without_overwrite(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(handler, lambda event: {"fresh": 1})
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            await run(dp, bot, 3)

    async def test_overwrite_still_merges(self, bot: MockedBot):
        seen = []

        async def read(event, db) -> str:
            seen.append(db)
            return "ok"

        dp = Dispatcher(db="workflow")
        dp.message.register(read, lambda event: {"db": 1})
        with pytest.warns(RuntimeWarning):
            await run(dp, bot)
        assert seen == [1]


class TestFilterCombinators:
    def test_no_operators_on_filter(self):
        class Always(Filter):
            async def __call__(self, event) -> bool:
                return True

        with pytest.raises(TypeError):
            Always() & Always()  # type: ignore[operator]
        with pytest.raises(TypeError):
            Always() | Always()  # type: ignore[operator]


class TestNestedAndLegacyPath:
    async def test_marked_filters_inside_logic_filters_and_observer_trigger(self, bot: MockedBot):
        from aiogram.filters import and_f

        inline_probe, inline_seen = make_probe()
        thread_probe, thread_seen = make_probe()
        dp = Dispatcher()
        dp.message.register(handler, and_f(inline(inline_probe), thread_probe))
        await run(dp, bot)
        assert inline_seen == [threading.get_ident()]
        assert thread_seen[0] != threading.get_ident()

        from aiogram.dispatcher.event.handler import FilterObject

        direct, direct_seen = make_probe()
        assert await FilterObject(inline(direct)).call(object()) is True
        assert direct_seen == [threading.get_ident()]


class TestReviewFixes:
    async def test_error_routing_follows_the_dispatcher_mode(self, bot: MockedBot):
        seen: list[int] = []

        def error_filter(event) -> bool:
            seen.append(threading.get_ident())
            return True

        async def failing(event) -> None:
            raise ValueError

        async def on_error(event) -> str:
            return "ok"

        dp = Dispatcher(sync_filters="thread")
        dp.message.register(failing)
        dp.errors.register(on_error, error_filter)
        await dp.feed_update(bot, update())
        assert seen and seen[0] != threading.get_ident()

    def test_marker_keeps_the_filter_flags(self):
        class Flagged(Filter):
            def __call__(self, event) -> bool:  # type: ignore[override]
                return True

            def update_handler_flags(self, flags) -> None:
                flags["flagged"] = True

        router = Router()
        router.message.register(handler, blocking(Flagged()))
        assert router.message.handlers[0].flags["flagged"] is True

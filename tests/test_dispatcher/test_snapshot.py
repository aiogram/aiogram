import copy
import gc
import threading
import warnings
import weakref
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from aiogram import Dispatcher, Router
from aiogram.dispatcher import snapshot
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.dispatcher.snapshot import (
    EpochDict,
    EpochList,
    SnapshotHolder,
    register_snapshot_capture,
)
from aiogram.dispatcher.table import compile_table, execute
from aiogram.filters.execution import SyncFilterMode
from aiogram.fsm.scene import Scene, SceneRegistry
from tests.mocked_bot import MockedBot
from tests.test_dispatcher.test_table import recorder, update


async def outer_pass(handler, event, data):
    return await handler(event, data)


@pytest.fixture
def captures() -> Iterator[dict[str, Any]]:
    saved = dict(snapshot._captures)
    yield snapshot._captures
    snapshot._captures.clear()
    snapshot._captures.update(saved)


@pytest.fixture
def holders() -> Iterator[list[SnapshotHolder]]:
    made: list[SnapshotHolder] = []
    yield made
    for holder in made:
        holder.close()


def hold(holders: list[SnapshotHolder], dp: Dispatcher) -> SnapshotHolder:
    holder = SnapshotHolder(dp)
    holders.append(holder)
    return holder


def mutations() -> list[tuple[str, Callable[[Dispatcher, Router], Any]]]:
    async def handler(event: Any) -> None: ...

    class S(Scene, state="mutations"):
        pass

    return [
        ("register", lambda dp, r: r.message.register(handler)),
        ("decorator", lambda dp, r: r.message()(handler)),
        ("observer.filter", lambda dp, r: r.message.filter(lambda m: True)),
        ("handlers.clear", lambda dp, r: r.message.handlers.clear()),
        ("outer_middleware", lambda dp, r: r.message.outer_middleware(outer_pass)),
        ("middleware", lambda dp, r: r.message.middleware(outer_pass)),
        (
            "middleware.unregister",
            lambda dp, r: r.callback_query.middleware.unregister(outer_pass),
        ),
        ("include_router", lambda dp, r: r.include_router(Router())),
        ("sub_routers.pop", lambda dp, r: r.sub_routers.pop()),
        ("flags[]", lambda dp, r: r.flags.__setitem__("x", 1)),
        ("flags=", lambda dp, r: setattr(r, "flags", {"x": 1})),
        ("workflow_data[]", lambda dp, r: dp.workflow_data.__setitem__("x", 1)),
        ("workflow_data=", lambda dp, r: setattr(dp, "workflow_data", {"x": 1})),
        ("tracers.append", lambda dp, r: dp.tracers.append(object())),
        ("tracers=", lambda dp, r: setattr(dp, "tracers", [])),
        ("param_resolvers.append", lambda dp, r: dp.param_resolvers.append(object())),
        ("param_resolvers=", lambda dp, r: setattr(dp, "param_resolvers", [])),
        ("dependency_overrides[]", lambda dp, r: dp.dependency_overrides.__setitem__(len, abs)),
        ("dependency_overrides=", lambda dp, r: setattr(dp, "dependency_overrides", {})),
        ("sync_filters", lambda dp, r: setattr(dp, "sync_filters", SyncFilterMode.THREAD)),
        ("_on_handler_result", lambda dp, r: setattr(dp, "_on_handler_result", None)),
        ("SceneRegistry.add", lambda dp, r: SceneRegistry(r, register_on_add=False).add(S)),
    ]


def graph() -> tuple[Dispatcher, Router]:
    dp, router = Dispatcher(), Router(name="r")
    dp.include_router(router)
    router.callback_query.middleware(outer_pass)  # for middleware.unregister
    router.include_router(Router())  # for sub_routers.pop
    return dp, router


class TestEpoch:
    @pytest.mark.parametrize(("name", "mutate"), mutations(), ids=[m[0] for m in mutations()])
    def test_every_mutation_site_invalidates_the_cache(self, name, mutate):
        dp, router = graph()
        cached = dp._compiled()
        assert dp._compiled() is cached

        mutate(dp, router)

        assert snapshot.epoch() > cached.epoch
        assert dp._compiled() is not cached

    def test_epoch_list_and_dict_mutators_bump(self):
        items: EpochList[int] = EpochList(None, [3, 1, 2])
        steps: list[Callable[[], Any]] = [
            lambda: items.append(4),
            lambda: items.extend([5]),
            lambda: items.insert(0, 0),
            lambda: items.remove(0),
            items.pop,
            items.sort,
            items.reverse,
            lambda: items.__setitem__(0, 9),
            lambda: items.__delitem__(0),
            lambda: items.__iadd__([7]),
            lambda: items.__imul__(1),
            items.clear,
        ]
        mapping: EpochDict[str, int] = EpochDict(None, a=1)
        steps += [
            lambda: mapping.__setitem__("b", 2),
            lambda: mapping.__delitem__("b"),
            lambda: mapping.update(c=3),
            lambda: mapping.setdefault("d", 4),
            lambda: mapping.pop("d"),
            mapping.popitem,
            lambda: mapping.__ior__({"e": 5}),
            mapping.clear,
        ]
        for step in steps:
            before = snapshot.epoch()
            step()
            assert snapshot.epoch() > before, step

    def test_containers_stay_plain_types(self):
        dp = Dispatcher(answer=42)
        assert isinstance(dp.workflow_data, dict)
        assert dp.workflow_data == {"answer": 42}
        assert dp["answer"] == 42
        assert isinstance(dp.tracers, list)
        assert isinstance(dp.message.handlers, list)
        assert isinstance(dp.sub_routers, list)

    def test_deepcopy_keeps_owner_in_the_copy(self):
        dp = Dispatcher(answer=42)
        clone = copy.deepcopy(dp.workflow_data)
        assert clone == {"answer": 42}
        assert clone._owner is not dp
        assert copy.copy(dp.tracers)._owner is dp

    def test_flags_setter_normalizes(self):
        router = Router(flags={"a": 1})
        router.flags = {"b": 2}
        assert router.flags == {"b": 2}
        assert isinstance(router.flags, EpochDict)


class TestFeedUpdateCache:
    async def test_no_mutation_reuses_the_snapshot(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(recorder([], "h"))
        await dp.feed_update(bot, update())
        cached = dp._snapshot
        await dp.feed_update(bot, update())

        assert cached is not None
        assert dp._snapshot is cached

    async def test_register_after_first_feed_applies_next_feed(self, bot: MockedBot):
        dp = Dispatcher()
        assert await dp.feed_update(bot, update()) is UNHANDLED

        dp.message.register(recorder([], "late"))

        assert await dp.feed_update(bot, update()) == "late"

    async def test_include_router_after_first_feed(self, bot: MockedBot):
        dp, router = Dispatcher(), Router()
        router.message.register(recorder([], "child"))
        assert await dp.feed_update(bot, update()) is UNHANDLED

        dp.include_router(router)

        assert await dp.feed_update(bot, update()) == "child"

    async def test_workflow_data_mutation_applies_next_feed(self, bot: MockedBot):
        log: list[Any] = []
        dp = Dispatcher(value=1)
        dp.message.register(recorder(log, "h"))
        await dp.feed_update(bot, update())

        dp.workflow_data["value"] = 2
        await dp.feed_update(bot, update())

        assert [data["value"] for _, data in log] == [1, 2]

    async def test_listen_update_uses_the_cache(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(recorder([], "h"))
        cached = dp._compiled()

        assert await dp._listen_update(update()) == "h"
        assert dp._snapshot is cached

    def test_containers_are_copied_not_aliased(self):
        dp = Dispatcher(value=1)
        tracer, resolver = object(), object()
        dp.tracers.append(tracer)
        dp.param_resolvers.append(resolver)
        dp.dependency_overrides[len] = abs
        table = dp._compiled()
        dp.workflow_data["value"] = 2
        dp.tracers.clear()
        dp.param_resolvers.clear()
        dp.dependency_overrides.clear()

        assert table.workflow_data == {"value": 1}
        assert table.tracers == (tracer,)
        assert table.param_resolvers == (resolver,)
        assert table.dependency_overrides == {len: abs}

    def test_concurrent_compiles_are_equivalent(self):
        dp = Dispatcher()
        for i in range(20):
            router = Router(name=f"r{i}")
            router.message.register(recorder([], f"h{i}"))
            router.callback_query.register(recorder([], f"c{i}"))
            dp.include_router(router)
        barrier = threading.Barrier(8)
        results: list[Any] = []

        def work() -> None:
            barrier.wait()
            results.append(compile_table(dp))

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        def shape(table: Any) -> Any:
            return (
                table.epoch,
                table.routers,
                {
                    name: [c.handler.callback for c in plan.candidates]
                    for name, plan in table.by_event.items()
                },
            )

        assert len(results) == 8
        assert all(shape(table) == shape(results[0]) for table in results)


class TestSnapshotHolder:
    async def test_holder_keeps_the_old_graph_until_refresh(
        self, bot: MockedBot, holders: list[SnapshotHolder]
    ):
        dp = Dispatcher()
        dp.message.register(recorder([], "old"))
        holder = hold(holders, dp)

        with pytest.warns(RuntimeWarning, match="runner.refresh"):
            dp.message.handlers.clear()
        dp.message.register(recorder([], "new"))

        assert await execute(holder.current, bot, update(), {}) == "old"
        assert await dp.feed_update(bot, update()) == "new"
        holder.refresh()
        assert await execute(holder.current, bot, update(), {}) == "new"

    def test_warning_fires_once_per_holder_and_object(self, holders: list[SnapshotHolder]):
        dp, router = graph()
        hold(holders, dp)

        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")
            router.message.register(recorder([], "a"))
            router.message.register(recorder([], "b"))
            router.flags["x"] = 1
            dp.workflow_data["x"] = 1
            dp.workflow_data["y"] = 1

        assert [str(w.message).split(" was ")[0] for w in record] == [repr(router), repr(dp)]
        assert all(w.category is RuntimeWarning for w in record)

    def test_refresh_resets_the_warning(self, holders: list[SnapshotHolder]):
        dp = Dispatcher()
        holder = hold(holders, dp)
        with pytest.warns(RuntimeWarning):
            dp.workflow_data["x"] = 1

        holder.refresh()

        with pytest.warns(RuntimeWarning):
            dp.workflow_data["x"] = 2

    def test_two_holders_are_independent(self, holders: list[SnapshotHolder]):
        dp = Dispatcher()
        first = hold(holders, dp)
        with pytest.warns(RuntimeWarning):
            dp.workflow_data["x"] = 1
        second = hold(holders, dp)

        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")
            dp.workflow_data["x"] = 2

        assert len(record) == 1  # second only: first already warned for dp
        assert first.current.workflow_data == {}
        assert second.current.workflow_data == {"x": 1}

    def test_objects_outside_the_graph_do_not_warn(self, holders: list[SnapshotHolder]):
        dp, other = Dispatcher(), Router()
        hold(holders, dp)

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            other.message.register(recorder([], "x"))
            Dispatcher().workflow_data["x"] = 1

    def test_closed_holder_does_not_warn(self):
        dp = Dispatcher()
        SnapshotHolder(dp).close()

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            dp.workflow_data["x"] = 1

    def test_holder_is_not_kept_alive(self):
        dp = Dispatcher()
        ref = weakref.ref(SnapshotHolder(dp))
        gc.collect()

        assert ref() is None
        assert not list(snapshot._holders)

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda dp: dp.message.register(recorder([], "x")),
            lambda dp: dp.message()(recorder([], "x")),
            lambda dp: dp.include_router(Router()),
            lambda dp: dp.message.outer_middleware(outer_pass),
            lambda dp: dp.workflow_data.update(x=1),
            lambda dp: setattr(dp, "flags", {}),
        ],
        ids=["register", "decorator", "include_router", "middleware", "workflow_data", "flags"],
    )
    def test_warning_points_at_the_caller(self, mutate, holders: list[SnapshotHolder]):
        dp = Dispatcher()
        hold(holders, dp)

        with pytest.warns(RuntimeWarning) as record:
            mutate(dp)

        assert record[0].filename == __file__


class TestCaptures:
    def test_capture_result_is_stored(self, captures: dict[str, Any]):
        seen: list[Any] = []

        def capture(dp: Dispatcher, table: Any) -> str:
            seen.append((dp, table.routers))
            return "value"

        register_snapshot_capture("test", capture)
        dp = Dispatcher()
        table = dp._compiled()

        assert table.captures["test"] == "value"
        assert seen == [(dp, frozenset({dp}))]

    def test_raising_capture_fails_the_compile(self, captures: dict[str, Any]):
        def capture(dp: Dispatcher, table: Any) -> None:
            raise LookupError("boom")

        register_snapshot_capture("test", capture)
        dp = Dispatcher()
        with pytest.raises(LookupError, match="boom"):
            dp._compiled()
        assert dp._snapshot is None

    def test_no_captures_leave_an_empty_mapping(self, captures: dict[str, Any]):
        captures.clear()
        assert dict(Dispatcher()._compiled().captures) == {}


class TestScenes:
    def test_scene_added_after_start_is_absent_until_refresh(self, holders: list[SnapshotHolder]):
        class First(Scene, state="first"):
            pass

        class Late(Scene, state="late"):
            pass

        dp = Dispatcher()
        registry = SceneRegistry(dp)
        registry.add(First)
        holder = hold(holders, dp)

        with pytest.warns(RuntimeWarning):
            registry.add(Late)

        assert dict(holder.current.captures["scenes"][registry]) == {"first": First}
        holder.refresh()
        assert dict(holder.current.captures["scenes"][registry]) == {
            "first": First,
            "late": Late,
        }

    def test_registry_outside_the_graph_is_not_captured(self):
        SceneRegistry(Router())
        dp = Dispatcher()
        registry = SceneRegistry(dp)

        assert list(dp._compiled().captures["scenes"]) == [registry]


class TestReviewFixes:
    async def test_world_deepcopy_after_feed(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(recorder([], "h"))
        await dp.feed_update(bot, update())

        clone = copy.deepcopy(dp)

        assert clone._snapshot is None
        assert dp._snapshot is not None
        assert await clone.feed_update(bot, update()) == "h"

    async def test_replaced_handlers_keep_tracking(self, bot: MockedBot):
        dp = Dispatcher()
        dp.message.register(recorder([], "old"))
        assert await dp.feed_update(bot, update()) == "old"

        dp.message.handlers = []
        assert isinstance(dp.message.handlers, EpochList)
        assert await dp.feed_update(bot, update()) is UNHANDLED

        dp.message.register(recorder([], "new"))
        assert await dp.feed_update(bot, update()) == "new"

    async def test_replaced_sub_routers_keep_tracking(self, bot: MockedBot):
        dp, old, new = Dispatcher(), Router(), Router()
        old.message.register(recorder([], "old"))
        new.message.register(recorder([], "new"))
        dp.include_router(old)
        assert await dp.feed_update(bot, update()) == "old"

        dp.sub_routers = []
        assert isinstance(dp.sub_routers, EpochList)
        assert await dp.feed_update(bot, update()) is UNHANDLED

        dp.include_router(new)
        assert await dp.feed_update(bot, update()) == "new"

    def test_no_op_dict_calls_do_not_bump(self):
        dp = Dispatcher(x=1)
        before = snapshot.epoch()
        dp.workflow_data.setdefault("x", 2)
        dp.workflow_data.pop("missing", None)
        assert snapshot.epoch() == before
        dp.workflow_data.setdefault("y", 2)
        dp.workflow_data.pop("y")
        assert snapshot.epoch() == before + 2

    def test_reregistering_the_same_capture_replaces_it(self, captures: dict[str, Any]):
        # A module imported twice (reload, --cov of one module) registers a new function object
        def make(value: str) -> Callable[[Dispatcher, Any], str]:
            def capture(dp: Dispatcher, table: Any) -> str:
                return value

            return capture

        register_snapshot_capture("test", make("old"))
        register_snapshot_capture("test", make("new"))

        assert Dispatcher()._compiled().captures["test"] == "new"

    def test_reregistering_another_capture_under_a_taken_name_raises(
        self, captures: dict[str, Any]
    ):
        def first(dp: Dispatcher, table: Any) -> None: ...

        register_snapshot_capture("test", first)
        register_snapshot_capture("test", first)
        with pytest.raises(ValueError, match="already registered"):
            register_snapshot_capture("test", lambda dp, table: None)

    def test_refresh_recompiles_when_a_mutation_raced_it(
        self, holders: list[SnapshotHolder], monkeypatch: pytest.MonkeyPatch
    ):
        dp = Dispatcher()
        stale = dp._compiled()
        compiled = dp._compiled

        def racing() -> Any:
            table = compiled()
            if table is stale:  # a mutation lands after the compile, before registration
                dp.message.register(recorder([], "late"))
            return table

        monkeypatch.setattr(dp, "_compiled", racing)
        holder = hold(holders, dp)

        assert holder.current is not stale
        assert "message" in holder.current.by_event

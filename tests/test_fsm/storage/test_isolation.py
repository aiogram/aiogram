import asyncio
import concurrent.futures
import copy
import gc
import logging
import pickle
import random
import sys
import threading
import types
import weakref
from collections.abc import Generator
from contextlib import nullcontext
from unittest.mock import AsyncMock, patch

import pytest
from redis.exceptions import LockError

from aiogram.fsm.storage.base import BaseEventIsolation, IsolationScope, StorageKey
from aiogram.fsm.storage.memory import (
    DisabledEventIsolation,
    SimpleEventIsolation,
    _IsolationHandle,
)
from aiogram.fsm.storage.redis import (
    RedisEventIsolation,
    RedisStorage,
    _RedisIsolationHandle,
)


@pytest.mark.parametrize(
    "isolation",
    ["redis_isolation", "lock_isolation", "disabled_isolation"],
    indirect=True,
)
class TestIsolations:
    async def test_lock(
        self,
        isolation: BaseEventIsolation,
        storage_key: StorageKey,
    ):
        async with isolation.lock(key=storage_key):
            assert True, "Are you kidding me?"


class TestRedisEventIsolation:
    def test_create_isolation(self):
        fake_redis = object()
        storage = RedisStorage(redis=fake_redis)
        isolation = storage.create_isolation()
        assert isinstance(isolation, RedisEventIsolation)
        assert isolation.redis is fake_redis
        assert isolation.key_builder is storage.key_builder

    def test_init_without_key_builder(self):
        redis = AsyncMock()
        isolation = RedisEventIsolation(redis=redis)
        assert isolation.redis is redis

        assert isolation.key_builder is not None

    def test_init_with_key_builder(self):
        redis = AsyncMock()
        key_builder = AsyncMock()
        isolation = RedisEventIsolation(redis=redis, key_builder=key_builder)
        assert isolation.redis is redis
        assert isolation.key_builder is key_builder

    def test_create_from_url(self):
        with patch("redis.asyncio.connection.ConnectionPool.from_url") as pool:
            isolation = RedisEventIsolation.from_url("redis://localhost:6379/0")
            assert isinstance(isolation, RedisEventIsolation)
            assert isolation.redis is not None
            assert isolation.key_builder is not None

            pool.assert_called_once_with("redis://localhost:6379/0")

    async def test_close(self):
        isolation = RedisEventIsolation(redis=AsyncMock())
        await isolation.close()

        # close is not called because connection should be closed from the storage
        # assert isolation.redis.close.called_once()


def key(n: int = 0) -> StorageKey:
    return StorageKey(bot_id=42, chat_id=n, user_id=n)


async def turns(n: int = 3) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


class LoopThread:
    """An event loop running in its own thread; `run` executes a coroutine there."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def submit(self, coro) -> concurrent.futures.Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def block(self) -> threading.Event:
        """Park the loop inside a callback until the returned event is set."""
        parked, release = threading.Event(), threading.Event()

        def park() -> None:
            parked.set()
            release.wait(5)

        self.loop.call_soon_threadsafe(park)
        assert parked.wait(5)
        return release

    def stop(self, close: bool = True) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        if close:
            self.loop.close()


@pytest.fixture
def loop_thread():
    thread = LoopThread()
    yield thread
    if not thread.loop.is_closed():
        thread.stop()


class TestSimpleEventIsolationTable:
    async def test_lock_yields_the_handle(self):
        isolation = SimpleEventIsolation()
        handle = isolation.lock(key())
        assert isinstance(handle, _IsolationHandle)
        async with handle as yielded:
            assert yielded is handle
            assert list(isolation._locks) == [key()]
        assert isolation._locks == {}

    async def test_reentry_of_one_handle_is_refused(self):
        isolation = SimpleEventIsolation()
        handle = isolation.lock(key())
        async with handle:
            with pytest.raises(RuntimeError, match="already entered"):
                async with asyncio.timeout(5):  # without the guard this waits forever
                    await handle.__aenter__()
        assert isolation._locks == {}

    async def test_released_on_exception(self):
        isolation = SimpleEventIsolation()
        with pytest.raises(ZeroDivisionError):
            async with isolation.lock(key()):
                1 / 0  # noqa: B018
        assert isolation._locks == {}

    async def test_pruned_after_release(self):
        isolation = SimpleEventIsolation()
        for i in range(10_000):
            async with isolation.lock(key(i)):
                pass
        assert isolation._locks == {}

    async def test_close_keeps_holders(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()):
            await isolation.close()
            waiter = asyncio.create_task(self._enter(isolation, key()))
            await turns()
            assert not waiter.done()  # a second holder is not admitted
        async with asyncio.timeout(5):
            await waiter
        assert isolation._locks == {}

    async def test_fifo_and_no_barging(self):
        isolation = SimpleEventIsolation()
        order: list[str] = []

        async def worker(name: str) -> None:
            async with isolation.lock(key()):
                order.append(name)
                await turns(2)

        async with isolation.lock(key()):
            waiters = []
            for i in range(5):
                waiters.append(asyncio.create_task(worker(f"w{i}")))
                await turns(1)
        # The key is granted to w0 but w0 has not run yet: a newcomer must queue behind w4.
        newcomer = asyncio.create_task(worker("newcomer"))
        async with asyncio.timeout(5):
            await asyncio.gather(*waiters, newcomer)
        assert order == ["w0", "w1", "w2", "w3", "w4", "newcomer"]
        assert isolation._locks == {}

    async def test_fifo_across_loops(self, loop_thread):
        isolation = SimpleEventIsolation()
        order: list[str] = []

        async def worker(name: str) -> None:
            async with isolation.lock(key()):
                order.append(name)

        async with isolation.lock(key()):
            futures = []
            for i in range(4):
                if i % 2:
                    futures.append(asyncio.ensure_future(worker(f"w{i}")))
                else:
                    futures.append(asyncio.wrap_future(loop_thread.submit(worker(f"w{i}"))))
                while len(isolation._locks[key()].waiters or ()) <= i:
                    await asyncio.sleep(0.001)
        async with asyncio.timeout(5):
            await asyncio.gather(*futures)
        assert order == ["w0", "w1", "w2", "w3"]
        assert isolation._locks == {}

    async def test_cancel_while_queued(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()):
            first = asyncio.create_task(self._enter(isolation, key()))
            second = asyncio.create_task(self._enter(isolation, key()))
            await turns()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert len(isolation._locks[key()].waiters) == 1
        async with asyncio.timeout(5):
            await second
        assert isolation._locks == {}

    async def test_cancel_after_grant_passes_the_lock_on(self):
        isolation = SimpleEventIsolation()
        holder = isolation.lock(key())
        await holder.__aenter__()
        first = asyncio.create_task(self._enter(isolation, key()))
        second = asyncio.create_task(self._enter(isolation, key()))
        await turns()
        await holder.__aexit__(None, None, None)
        entry = isolation._locks[key()]
        assert entry.holder is not holder  # granted to the first waiter, which has not run yet
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        async with asyncio.timeout(5):
            await second
        assert isolation._locks == {}

    @pytest.mark.parametrize("cancel_first", [False, True])
    async def test_cancel_between_grant_and_resumption_across_loops(
        self, loop_thread, cancel_first
    ):
        """
        The waiter's loop is parked while the key is granted to it, so its wake-up and the
        cancellation are both pending there; either order must leave exactly one owner.
        """
        isolation = SimpleEventIsolation()
        holder = isolation.lock(key())
        await holder.__aenter__()
        remote = loop_thread.submit(self._enter(isolation, key()))
        while not isolation._locks[key()].waiters:
            await asyncio.sleep(0.001)
        remote_handle = isolation._locks[key()].waiters[0]
        local = asyncio.create_task(self._enter(isolation, key()))
        await turns()
        unpark = loop_thread.block()
        tasks = asyncio.all_tasks(loop_thread.loop)
        if cancel_first:
            for task in tasks:
                loop_thread.loop.call_soon_threadsafe(task.cancel)
        await holder.__aexit__(None, None, None)  # grant: queued wake-up on the parked loop
        assert isolation._locks[key()].holder is remote_handle
        if not cancel_first:
            for task in tasks:
                loop_thread.loop.call_soon_threadsafe(task.cancel)
        unpark.set()
        with pytest.raises(concurrent.futures.CancelledError):
            remote.result(5)
        async with asyncio.timeout(5):
            await local  # the cancelled waiter passed the key on across loops
        assert isolation._locks == {}

    async def test_closed_waiter_loop_is_skipped(self, monkeypatch):
        unraisable = self._capture_errors(monkeypatch)
        isolation = SimpleEventIsolation()
        holder = isolation.lock(key())
        await holder.__aenter__()

        dead = LoopThread()
        dead.submit(self._enter(isolation, key()))
        while not isolation._locks[key()].waiters:
            await asyncio.sleep(0.001)
        dead.stop()  # closed with the waiter still pending, as a loop.close() without cancel
        local = asyncio.create_task(self._enter(isolation, key()))
        await turns()

        await holder.__aexit__(None, None, None)
        async with asyncio.timeout(5):
            await local
        assert isolation._locks == {}
        del dead
        gc.collect()  # finalizes the dead waiter's coroutine, already skipped
        await asyncio.sleep(0.05)  # the finalizer's helper thread
        assert unraisable == []
        assert isolation._locks == {}

    async def test_failed_wake_rechecks_ownership(self):
        """
        The key is granted to a waiter whose loop closes before the wake-up is scheduled,
        and that waiter was cancelled and passed the key on meanwhile: the releaser must not
        release it a second time.
        """
        isolation = SimpleEventIsolation()
        holder = isolation.lock(key())
        await holder.__aenter__()
        local = asyncio.create_task(self._enter(isolation, key()))
        await turns()

        class ClosingLoop:
            def call_soon_threadsafe(self, *args):
                isolation._abandon(entry, ghost)  # cancelled meanwhile: passes the key on
                raise RuntimeError("Event loop is closed")

        entry = isolation._locks[key()]
        ghost = isolation.lock(key())
        ghost._loop, ghost._future = ClosingLoop(), None
        entry.waiters.appendleft(ghost)

        await holder.__aexit__(None, None, None)
        async with asyncio.timeout(5):
            await local
        assert isolation._locks == {}

    async def test_finalized_holder_releases_off_thread(self, monkeypatch):
        """
        A task left inside the lock when its loop is closed releases the key when its
        coroutine is finalized, even if the GC runs while this thread holds the mutex.
        """
        errors = self._capture_errors(monkeypatch)
        isolation = SimpleEventIsolation()
        dead = LoopThread()
        held = threading.Event()

        async def hold_forever() -> None:
            async with isolation.lock(key()):
                held.set()
                await asyncio.Event().wait()

        dead.submit(hold_forever())
        assert held.wait(5)
        waiter = asyncio.create_task(self._enter(isolation, key()))
        await turns()
        dead.stop()  # closed without cancelling the holder
        del dead

        collector = threading.Thread(target=self._collect_holding, args=(isolation,), daemon=True)
        collector.start()
        collector.join(5)
        assert not collector.is_alive()  # the finalizer did not block on the mutex
        async with asyncio.timeout(5):
            await waiter
        assert isolation._locks == {}
        assert errors == []

    async def test_copy(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()):
            shallow = copy.copy(isolation)
            assert shallow._locks is isolation._locks
            assert shallow._mutex is isolation._mutex
            deep = copy.deepcopy(isolation)
            assert deep._locks == {}
            assert deep._mutex is not isolation._mutex
            restored = pickle.loads(pickle.dumps(isolation))
            assert restored._locks == {}
            async with asyncio.timeout(5), deep.lock(key()):  # the copy is not held
                pass
        assert isolation._locks == {}

    def test_deep_copy_keeps_subclass_attributes(self):
        class Tuned(SimpleEventIsolation):
            def __init__(self) -> None:
                super().__init__()
                self.tuned = True

        clone = copy.deepcopy(Tuned())
        assert clone.tuned is True
        assert clone._locks == {}

    @staticmethod
    async def _enter(isolation: SimpleEventIsolation, storage_key: StorageKey) -> None:
        async with isolation.lock(storage_key):
            await asyncio.sleep(0)

    @staticmethod
    def _collect_holding(isolation: SimpleEventIsolation) -> None:
        with isolation._mutex:
            gc.collect()

    @staticmethod
    def _capture_errors(monkeypatch) -> list[object]:
        errors: list[object] = []
        monkeypatch.setattr(sys, "unraisablehook", errors.append)
        monkeypatch.setattr(threading, "excepthook", errors.append)
        return errors


class TestSimpleEventIsolationThreads:
    def test_one_holder_at_a_time_under_8_threads(self):
        """3000 trials: 8 threads, one loop each, race the first acquire of a fresh key."""
        isolation = SimpleEventIsolation()
        threads, trials = 8, 3000
        barrier = threading.Barrier(threads)
        guard = threading.Lock()
        holders: dict[int, int] = {}
        overlaps = acquired = 0

        async def worker() -> None:
            nonlocal overlaps, acquired
            for trial in range(trials):
                barrier.wait(5)
                async with asyncio.timeout(5), isolation.lock(key(trial)):
                    with guard:
                        holders[trial] = holders.get(trial, 0) + 1
                        overlaps += holders[trial] > 1
                        acquired += 1
                    await asyncio.sleep(0)
                    with guard:
                        holders[trial] -= 1

        errors = self._run_threads(worker, threads)
        assert errors == []
        assert overlaps == 0
        assert acquired == threads * trials
        assert isolation._locks == {}

    def test_two_loops_share_one_isolation(self):
        """800 operations across 2 loops in 2 threads (3.x: 400/800 raised RuntimeError)."""
        isolation = SimpleEventIsolation()
        done = 0
        guard = threading.Lock()

        async def worker() -> None:
            nonlocal done
            for i in range(400):
                async with asyncio.timeout(5), isolation.lock(key(i % 4)):
                    await asyncio.sleep(0)
                    with guard:
                        done += 1

        assert self._run_threads(worker, 2) == []
        assert done == 800
        assert isolation._locks == {}

    def test_random_acquire_cancel_cycles_leave_no_entry(self):
        """10k seeded acquire/cancel cycles over 2 threads and 8 shared keys."""
        isolation = SimpleEventIsolation()
        guard = threading.Lock()
        holders: dict[StorageKey, int] = {}
        overlaps = 0

        async def hold(storage_key: StorageKey, steps: int) -> None:
            nonlocal overlaps
            async with isolation.lock(storage_key):
                with guard:
                    holders[storage_key] = holders.get(storage_key, 0) + 1
                    overlaps += holders[storage_key] > 1
                try:
                    await turns(steps)
                finally:
                    with guard:
                        holders[storage_key] -= 1

        async def worker(seed: int) -> None:
            rng = random.Random(seed)
            pending: set[asyncio.Task] = set()
            for _ in range(5000):
                task = asyncio.create_task(hold(key(rng.randrange(8)), rng.randrange(3)))
                pending.add(task)
                task.add_done_callback(pending.discard)
                if rng.random() < 0.3:
                    victim = rng.choice(list(pending))
                    victim.cancel()
                await turns(rng.randrange(2))
            async with asyncio.timeout(30):
                await asyncio.gather(*pending, return_exceptions=True)

        assert self._run_threads(worker, 2, seeds=True) == []
        assert overlaps == 0
        assert isolation._locks == {}

    @staticmethod
    def _run_threads(worker, count: int, seeds: bool = False) -> list[BaseException]:
        errors: list[BaseException] = []

        def target(i: int) -> None:
            try:
                asyncio.run(worker(i) if seeds else worker())
            except BaseException as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=target, args=(i,)) for i in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert not any(thread.is_alive() for thread in threads)
        return errors


class TestDisabledEventIsolation:
    async def test_lock_is_one_shared_null_context(self):
        isolation = DisabledEventIsolation()
        assert isolation.lock(key()) is isolation.lock(key(1))
        async with isolation.lock(key()) as handle, isolation.lock(key()):
            assert handle is None


class TestBaseEventIsolation:
    async def test_super_lock_is_a_null_context(self):
        class Logged(DisabledEventIsolation):
            def lock(self, key: StorageKey):
                return BaseEventIsolation.lock(self, key)

        async with Logged().lock(key()) as handle:
            assert handle is None


class TestSameTaskReentry:
    """PD-26: a task that acquires a key it holds gets an error, not a deadlock."""

    async def test_nested_lock_raises_and_leaves_the_table_consistent(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()) as outer:
            with pytest.raises(RuntimeError, match="release_isolation"):
                async with asyncio.timeout(1):
                    async with isolation.lock(key()):
                        pytest.fail("the nested lock must not be granted")
            assert outer.held
            assert isolation._locks[key()].holder is outer
            assert not isolation._locks[key()].waiters
        assert isolation._locks == {}

    async def test_other_key_is_not_nested(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key(1)), isolation.lock(key(2)):
            assert len(isolation._locks) == 2

    async def test_child_task_waits_for_the_parent(self):
        isolation = SimpleEventIsolation()
        order: list[str] = []

        async def child() -> None:
            async with isolation.lock(key()):
                order.append("child")

        async with isolation.lock(key()):
            task = asyncio.create_task(child())
            await turns()
            assert not task.done()
            order.append("parent")
        async with asyncio.timeout(1):
            await task
        assert order == ["parent", "child"]
        assert isolation._locks == {}


class _NoHandleIsolation(BaseEventIsolation):
    """A custom isolation whose lock yields None."""

    def lock(self, key):
        return nullcontext()

    async def close(self) -> None:
        pass


class TestReleaseIsolation:
    async def test_noop_without_a_key(self):
        scope = IsolationScope()
        async with scope.release_isolation():
            pass

    async def test_noop_for_disabled_isolation(self):
        isolation = DisabledEventIsolation()
        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
            async with scope.release_isolation():
                pass

    async def test_not_implemented_for_a_lock_that_yields_none(self):
        isolation = _NoHandleIsolation()
        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
            with pytest.raises(NotImplementedError, match="_NoHandleIsolation"):
                async with scope.release_isolation():
                    pytest.fail("the block must not run")

    async def test_disabled_subclass_with_its_own_lock_is_not_a_noop(self):
        class Locking(DisabledEventIsolation):
            def lock(self, key):
                return nullcontext()

        class Plain(DisabledEventIsolation):
            pass

        scope = IsolationScope(Plain(), None)
        async with scope.release_isolation():
            pass
        scope = IsolationScope(Locking(), None)
        with pytest.raises(NotImplementedError, match="Locking"):
            async with scope.release_isolation():
                pytest.fail("the block must not run")

    async def test_releases_and_takes_the_key_back(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
            async with scope.release_isolation():
                assert not handle.held
                assert isolation._locks == {}
                async with asyncio.timeout(1):
                    async with isolation.lock(key()):  # same task, no error: released
                        pass
            assert handle.held
            assert isolation._locks[key()].holder is handle
        assert isolation._locks == {}

    async def test_nested_release_raises(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
            async with scope.release_isolation():
                with pytest.raises(RuntimeError, match="does not hold"):
                    async with scope.release_isolation():
                        pytest.fail("the block must not run")
            assert handle.held

    async def test_after_the_update_ended_raises(self):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
        with pytest.raises(RuntimeError, match="does not hold"):
            async with scope.release_isolation():
                pytest.fail("the block must not run")

    async def test_cancelled_while_taking_the_key_back(self):
        isolation = SimpleEventIsolation()
        released, go = asyncio.Event(), asyncio.Event()
        handles: list[_IsolationHandle] = []

        async def update() -> None:
            async with isolation.lock(key()) as handle:
                handles.append(handle)
                async with IsolationScope(isolation, handle).release_isolation():
                    released.set()
                    await go.wait()

        task = asyncio.create_task(update())
        async with asyncio.timeout(1):
            await released.wait()
        async with isolation.lock(key()) as other:
            go.set()
            await turns()
            assert len(isolation._locks[key()].waiters) == 1  # the update queues to get back
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not handles[0].held
            assert isolation._locks[key()].holder is other  # the other holder's key is intact
            assert not isolation._locks[key()].waiters
        assert isolation._locks == {}


class TestReleaseHooks:
    async def test_lifo_once_and_not_run_by_release_isolation(self):
        isolation = SimpleEventIsolation()
        order: list[int] = []

        def hook(n: int):
            async def run() -> None:
                order.append(n)

            return run

        async with isolation.lock(key()) as handle:
            scope = IsolationScope(isolation, handle)
            for n in range(3):
                scope.add_release_hook(hook(n))
            async with scope.release_isolation():
                pass
            assert order == []
            await scope.run_release_hooks()
            assert order == [2, 1, 0]
            await scope.run_release_hooks()
            assert order == [2, 1, 0]

    async def test_failing_hook_is_reported_and_the_rest_run(self):
        scope = IsolationScope()
        reported: list[Exception] = []
        ran: list[str] = []
        error = ValueError("boom")

        async def bad() -> None:
            raise error

        async def good() -> None:
            ran.append("good")

        scope.add_release_hook(good)
        scope.add_release_hook(bad)
        scope.add_release_hook(good)
        await scope.run_release_hooks(reporter=reported.append)
        assert reported == [error]
        assert ran == ["good", "good"]

    async def test_cancellation_runs_the_rest_then_raises_the_first(self):
        scope = IsolationScope()
        ran: list[str] = []

        async def good() -> None:
            ran.append("good")

        async def cancelled() -> None:
            raise asyncio.CancelledError

        async def interrupted() -> None:
            raise KeyboardInterrupt

        scope.add_release_hook(good)
        scope.add_release_hook(interrupted)
        scope.add_release_hook(good)
        scope.add_release_hook(cancelled)
        with pytest.raises(asyncio.CancelledError):
            await scope.run_release_hooks()
        assert ran == ["good", "good"]

    def test_closed_coroutine_stops_at_once(self):
        """A coroutine closed inside a hook (task finalized) must not await the next hook."""
        scope = IsolationScope()
        ran: list[str] = []

        @types.coroutine
        def pause() -> Generator[None, None, None]:
            yield

        async def suspend() -> None:
            ran.append("suspend")
            await pause()

        scope.add_release_hook(suspend)
        scope.add_release_hook(suspend)
        coro = scope.run_release_hooks()
        coro.send(None)
        coro.close()  # raised "coroutine ignored GeneratorExit" before the fix
        assert ran == ["suspend"]

    async def test_failing_hook_is_logged_by_default(self, caplog):
        scope = IsolationScope()

        async def bad() -> None:
            raise ValueError("boom")

        scope.add_release_hook(bad)
        with caplog.at_level(logging.ERROR, logger="aiogram.fsm"):
            await scope.run_release_hooks()
        records = [r for r in caplog.records if r.name == "aiogram.fsm"]
        assert len(records) == 1
        assert records[0].levelno == logging.ERROR
        assert isinstance(records[0].exc_info[1], ValueError)


def _warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "aiogram.fsm" and r.levelno == logging.WARNING]


def _timers(loop_call_later) -> list:
    return [
        c
        for c in loop_call_later.call_args_list
        if getattr(c.args[1], "__name__", "") == "_overdue"
    ]


class TestWarnAfter:
    async def test_hand_over_cancels_the_timer_of_the_ended_hold(self):
        isolation = SimpleEventIsolation(warn_after=10)
        async with isolation.lock(key()):
            waiter = asyncio.create_task(self._hold(isolation))
            await turns()
            entry = isolation._locks[key()]
            loop, timer = entry.timer
            assert loop is asyncio.get_running_loop()
            assert not timer.cancelled()
        assert timer.cancelled()
        async with asyncio.timeout(1):
            await waiter
        assert isolation._locks == {}

    @staticmethod
    async def _hold(isolation: SimpleEventIsolation) -> None:
        async with isolation.lock(key()):
            pass

    async def test_timer_of_an_ended_hold_is_cancelled_and_silent(self, caplog):
        isolation = SimpleEventIsolation(warn_after=10)
        loop = asyncio.get_running_loop()
        handles: list[asyncio.TimerHandle] = []
        call_later = loop.call_later

        def record(*args):
            handle = call_later(*args)
            handles.append(handle)
            return handle

        async with isolation.lock(key()):
            waiter = asyncio.create_task(self._hold(isolation))
            await turns()
            entry = isolation._locks[key()]
            hold = entry.hold
        async with asyncio.timeout(1):
            await waiter
        with patch.object(loop, "call_later", record):
            isolation._schedule(loop, 10, entry, hold)  # the entry is dropped: a stale hold
        assert handles[0].cancelled()
        assert entry.timer is None
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            isolation._overdue(entry, hold)
        assert caplog.records == []

    async def test_uncontended_long_hold_warns_once_on_release(self, caplog):
        isolation = SimpleEventIsolation(warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                await asyncio.sleep(0.1)
                assert _warnings(caplog) == []  # nobody waits: reported at release
        records = _warnings(caplog)
        assert len(records) == 1
        assert records[0].fsm_key == key()
        assert records[0].held_seconds >= 0.05

    async def test_uncontended_default_config_creates_no_timer(self, caplog):
        isolation = SimpleEventIsolation()
        loop = asyncio.get_running_loop()
        with (
            caplog.at_level(logging.WARNING, logger="aiogram.fsm"),
            patch.object(loop, "call_later", wraps=loop.call_later) as call_later,
        ):
            async with isolation.lock(key()):
                pass
        call_later.assert_not_called()
        assert _warnings(caplog) == []

    async def test_contended_warns_while_held(self, caplog):
        isolation = SimpleEventIsolation(warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                waiter = asyncio.create_task(self._enter(isolation))
                await asyncio.sleep(0.15)
                assert len(_warnings(caplog)) == 1  # before the release
            async with asyncio.timeout(1):
                await waiter
        records = _warnings(caplog)
        assert len(records) == 1
        assert records[0].fsm_key == key()
        assert records[0].held_seconds >= 0.05

    async def test_release_before_the_timer_fires_still_warns(self, caplog):
        isolation = SimpleEventIsolation(warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                await asyncio.sleep(0.1)  # uncontended: no timer yet
                waiter = asyncio.create_task(self._enter(isolation))
                await asyncio.sleep(0)  # the waiter queues, its zero-delay timer is not due yet
            async with asyncio.timeout(1):
                await waiter
        assert len(_warnings(caplog)) == 1

    async def test_dead_only_waiter_drops_the_entry(self, loop_thread):
        isolation = SimpleEventIsolation()
        async with isolation.lock(key()):
            dead = LoopThread()
            dead.submit(self._enter(isolation))
            while not isolation._locks[key()].waiters:
                await asyncio.sleep(0.001)
            dead.stop()  # closed with the only waiter pending
        assert isolation._locks == {}

    async def test_stale_timer_does_not_warn_about_the_next_holder(self, caplog):
        isolation = SimpleEventIsolation(warn_after=0.3)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                waiter = asyncio.create_task(self._enter(isolation, hold=0.2))
                await asyncio.sleep(0.2)  # the timer of this hold fires at 0.3
            # the waiter holds from 0.2 to 0.4 (< warn_after) while the stale timer fires
            async with asyncio.timeout(2):
                await waiter
        assert _warnings(caplog) == []
        assert isolation._locks == {}

    async def test_none_disables_warning_and_timer(self, caplog):
        isolation = SimpleEventIsolation(warn_after=None)
        loop = asyncio.get_running_loop()
        with (
            caplog.at_level(logging.WARNING, logger="aiogram.fsm"),
            patch.object(loop, "call_later", wraps=loop.call_later) as call_later,
        ):
            async with isolation.lock(key()):
                waiter = asyncio.create_task(self._enter(isolation, hold=0.05))
                await asyncio.sleep(0.05)
            async with asyncio.timeout(1):
                await waiter
            async with isolation.lock(key()):
                await asyncio.sleep(0.05)
        assert _timers(call_later) == []
        assert _warnings(caplog) == []

    async def test_granted_with_others_queued_arms_its_own_timer(self, caplog):
        isolation = SimpleEventIsolation(warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                second = asyncio.create_task(self._enter(isolation, hold=0.15, check=caplog))
                third = asyncio.create_task(self._enter(isolation))
                await turns()
            async with asyncio.timeout(2):
                await asyncio.gather(second, third)
        records = _warnings(caplog)
        assert len(records) == 1
        assert records[0].held_seconds >= 0.05

    async def test_cross_thread_waiter_timer_fires(self, caplog, loop_thread):
        isolation = SimpleEventIsolation(warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(key()):
                future = loop_thread.submit(self._enter(isolation))
                while len(isolation._locks[key()].waiters or ()) < 1:
                    await asyncio.sleep(0.001)
                await asyncio.sleep(0.15)
                assert len(_warnings(caplog)) == 1
            await asyncio.wrap_future(future)
        assert len(_warnings(caplog)) == 1
        assert isolation._locks == {}

    @staticmethod
    async def _enter(isolation, hold: float = 0, check=None) -> None:
        async with isolation.lock(key()):
            if check is None:
                await asyncio.sleep(hold)
                return
            await asyncio.sleep(hold)
            assert len(_warnings(check)) == 1  # warned while this hold lasts, not at its end


class TestRedisIsolationScope:
    """Against a live server (``--redis``); the memory counterparts run everywhere."""

    @staticmethod
    def make(base: RedisEventIsolation, **kwargs) -> RedisEventIsolation:
        return RedisEventIsolation(redis=base.redis, key_builder=base.key_builder, **kwargs)

    async def test_nested_lock_raises_before_any_network_call(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey
    ):
        async with redis_isolation.lock(storage_key) as outer:
            with patch.object(redis_isolation.redis, "lock") as new_lock:
                with pytest.raises(RuntimeError, match="release_isolation"):
                    async with asyncio.timeout(1):
                        await redis_isolation.lock(storage_key).__aenter__()
                new_lock.assert_not_called()
            assert outer.held

    async def test_release_isolation_releases_and_takes_back(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey
    ):
        got: list[str] = []

        async def other() -> None:
            async with redis_isolation.lock(storage_key):
                got.append("other")

        async with asyncio.timeout(5):
            async with redis_isolation.lock(storage_key) as handle:
                scope = IsolationScope(redis_isolation, handle)
                async with scope.release_isolation():
                    assert not handle.held
                    await asyncio.create_task(other())
                    assert got == ["other"]
                assert handle.held
                assert redis_isolation._holders[storage_key]() is asyncio.current_task()
        assert not handle.held
        assert storage_key not in redis_isolation._holders

    async def test_warn_after_while_held(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey, caplog
    ):
        isolation = self.make(redis_isolation, warn_after=0.05)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(storage_key):
                await asyncio.sleep(0.15)
                assert len(_warnings(caplog)) == 1
        records = _warnings(caplog)
        assert len(records) == 1
        assert records[0].fsm_key == storage_key
        assert records[0].held_seconds >= 0.05

    async def test_short_hold_does_not_warn_and_cancels_the_timer(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey, caplog
    ):
        isolation = self.make(redis_isolation, warn_after=0.2)
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(storage_key) as handle:
                assert handle._timer is not None
            assert handle._timer is None
            await asyncio.sleep(0.3)
        assert _warnings(caplog) == []

    async def test_warn_after_none_has_no_timer(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey
    ):
        isolation = self.make(redis_isolation, warn_after=None)
        async with isolation.lock(storage_key) as handle:
            assert handle._timer is None

    async def test_failed_acquire_raises_lock_error_and_holds_nothing(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey
    ):
        isolation = self.make(redis_isolation, lock_kwargs={"blocking_timeout": 0.05})
        holder_task = asyncio.current_task()
        async with isolation.lock(storage_key):

            async def other() -> _RedisIsolationHandle:
                handle = isolation.lock(storage_key)
                with pytest.raises(LockError):
                    await handle.__aenter__()
                return handle

            handle = await asyncio.create_task(other())
            assert not handle.held
            assert handle._timer is None
            assert isolation._holders[storage_key]() is holder_task
        assert storage_key not in isolation._holders

    async def test_expired_lock_honours_raise_on_release_error(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey, caplog
    ):
        isolation = self.make(redis_isolation, lock_kwargs={"timeout": 0.1}, warn_after=None)
        with pytest.raises(LockError):
            async with isolation.lock(storage_key):
                await asyncio.sleep(0.25)
        assert storage_key not in isolation._holders
        with caplog.at_level(logging.WARNING, logger="aiogram.fsm"):
            async with isolation.lock(storage_key) as handle:
                # the lock_kwargs option of redis-py 6+; set on the object for older floors
                handle._lock.raise_on_release_error = False
                await asyncio.sleep(0.25)
        assert not handle.held
        assert "expired before it was released" in caplog.text

    async def test_holder_entry_of_another_task_is_kept(
        self, redis_isolation: RedisEventIsolation, storage_key: StorageKey
    ):
        other = asyncio.create_task(asyncio.sleep(0))
        async with redis_isolation.lock(storage_key):
            redis_isolation._holders[storage_key] = weakref.ref(other)
        assert redis_isolation._holders[storage_key]() is other
        await other
        del redis_isolation._holders[storage_key]

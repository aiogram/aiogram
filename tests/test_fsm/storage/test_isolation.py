import asyncio
import concurrent.futures
import copy
import gc
import pickle
import random
import sys
import threading
from unittest.mock import AsyncMock, patch

import pytest

from aiogram.fsm.storage.base import BaseEventIsolation, StorageKey
from aiogram.fsm.storage.memory import (
    DisabledEventIsolation,
    SimpleEventIsolation,
    _IsolationHandle,
)
from aiogram.fsm.storage.redis import RedisEventIsolation, RedisStorage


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

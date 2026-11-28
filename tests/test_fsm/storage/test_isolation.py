import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from aiogram.fsm.storage.base import BaseEventIsolation, StorageKey
from aiogram.fsm.storage.memory import SimpleEventIsolation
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


class TestSimpleEventIsolation:
    async def test_pruned_after_release(self):
        isolation = SimpleEventIsolation()
        for i in range(100_000):
            async with isolation.lock(StorageKey(bot_id=42, chat_id=i, user_id=i)):
                pass
        assert len(isolation._locks) == 0

    async def test_no_duplicate_holders(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        holders = 0
        overlaps = 0

        async def worker(delay: int) -> None:
            nonlocal holders, overlaps
            for _ in range(delay):  # staggered arrivals: newcomers meet a queue mid-flight
                await asyncio.sleep(0)
            async with isolation.lock(storage_key):
                holders += 1
                overlaps += holders > 1
                await asyncio.sleep(0)
                holders -= 1

        for _ in range(20):
            async with asyncio.timeout(30):
                await asyncio.gather(*(worker(i % 7) for i in range(3000)))
            assert overlaps == 0
            assert isolation._locks == {}

    async def test_waiters_keep_entry(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        async with isolation.lock(storage_key):
            entry = isolation._locks[storage_key]
            waiter = asyncio.create_task(self._enter(isolation, storage_key))
            await asyncio.sleep(0)
            assert entry.users == 2
        await waiter
        assert isolation._locks == {}

    async def test_cancelled_waiter_leaves(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        async with isolation.lock(storage_key):
            entry = isolation._locks[storage_key]
            waiter = asyncio.create_task(self._enter(isolation, storage_key))
            await asyncio.sleep(0)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert entry.users == 1
            assert isolation._locks[storage_key] is entry
        assert isolation._locks == {}

    async def test_released_on_exception(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        with pytest.raises(ZeroDivisionError):
            async with isolation.lock(storage_key):
                1 / 0  # noqa: B018
        assert isolation._locks == {}

    async def test_close_clears(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        release = asyncio.Event()

        async def fresh_holder() -> None:
            async with isolation.lock(storage_key):
                await release.wait()

        async with isolation.lock(storage_key):
            await isolation.close()
            assert isolation._locks == {}
            task = asyncio.create_task(fresh_holder())
            await asyncio.sleep(0)
            fresh = isolation._locks[storage_key]
        # The holder of the cleared entry must not drop the fresh one.
        assert isolation._locks[storage_key] is fresh
        release.set()
        await task
        assert isolation._locks == {}

    async def test_reentry_refused(self, storage_key: StorageKey):
        isolation = SimpleEventIsolation()
        context = isolation.lock(storage_key)
        async with context:
            with pytest.raises(RuntimeError, match="already entered"):
                async with asyncio.timeout(5):  # without the guard this waits forever
                    await context.__aenter__()
        assert isolation._locks == {}

    async def test_exit_without_enter(self, storage_key: StorageKey):
        with pytest.raises(RuntimeError, match="not entered"):
            await SimpleEventIsolation().lock(storage_key).__aexit__(None, None, None)

    @staticmethod
    async def _enter(isolation: SimpleEventIsolation, key: StorageKey) -> None:
        async with isolation.lock(key):
            pass

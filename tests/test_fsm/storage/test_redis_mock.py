import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from redis.asyncio.cluster import RedisCluster

from aiogram.exceptions import DataNotDictLikeError
from aiogram.fsm.state import State
from aiogram.fsm.storage import redis as redis_storage_module
from aiogram.fsm.storage.base import StorageKey, StorageRecord, StorageWrite
from aiogram.fsm.storage.redis import RedisEventIsolation, RedisStorage

STORAGE_KEY = StorageKey(bot_id=1, chat_id=1, user_id=1)


class TestRedisStorageMock:
    def test_from_url(self):
        with patch("redis.asyncio.connection.ConnectionPool.from_url") as mock_pool:
            storage = RedisStorage.from_url("redis://localhost:6379/0")
            assert isinstance(storage, RedisStorage)
            mock_pool.assert_called_once_with("redis://localhost:6379/0")

    async def test_close(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.close()
        redis_mock.aclose.assert_called_once_with(close_connection_pool=True)

    async def test_set_state_none(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.set_state(key=STORAGE_KEY, state=None)
        redis_mock.delete.assert_called_once()

    async def test_set_state_string(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.set_state(key=STORAGE_KEY, state="test_state")
        redis_mock.set.assert_called_once()

    async def test_set_state_state_object(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.set_state(key=STORAGE_KEY, state=State(state="my_state"))
        redis_mock.set.assert_called_once()

    async def test_get_state_bytes(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = b"test_state"
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_state(key=STORAGE_KEY)
        assert result == "test_state"

    async def test_get_state_str(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = "test_state"
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_state(key=STORAGE_KEY)
        assert result == "test_state"

    async def test_get_state_none(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = None
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_state(key=STORAGE_KEY)
        assert result is None

    async def test_set_data_invalid(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        with pytest.raises(DataNotDictLikeError):
            await storage.set_data(key=STORAGE_KEY, data=())  # type: ignore[arg-type]

    async def test_set_data_empty(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.set_data(key=STORAGE_KEY, data={})
        redis_mock.delete.assert_called_once()

    async def test_set_data_non_empty(self):
        redis_mock = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        await storage.set_data(key=STORAGE_KEY, data={"foo": "bar"})
        redis_mock.set.assert_called_once()

    async def test_get_data_none(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = None
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_data(key=STORAGE_KEY)
        assert result == {}

    async def test_get_data_bytes(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = b'{"foo": "bar"}'
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_data(key=STORAGE_KEY)
        assert result == {"foo": "bar"}

    async def test_get_data_str(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = '{"foo": "bar"}'
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_data(key=STORAGE_KEY)
        assert result == {"foo": "bar"}

    async def test_get_value_uses_base_implementation(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = b'{"foo": "bar"}'
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_value(storage_key=STORAGE_KEY, dict_key="foo")
        assert result == "bar"

    async def test_get_value_default(self):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = None
        storage = RedisStorage(redis=redis_mock)
        result = await storage.get_value(storage_key=STORAGE_KEY, dict_key="missing", default="x")
        assert result == "x"

    @pytest.mark.parametrize("stored", [b'{"a": 1}', '{"a": 1}', None])
    async def test_get_data_raw_bypasses_json_loads(self, stored):
        redis_mock = AsyncMock()
        redis_mock.get.return_value = stored
        json_loads = MagicMock()
        storage = RedisStorage(redis=redis_mock, json_loads=json_loads)
        assert await storage._get_data_raw(key=STORAGE_KEY) == stored
        redis_mock.get.assert_called_once_with(storage.key_builder.build(STORAGE_KEY, "data"))
        json_loads.assert_not_called()

    async def test_raw_paths_only_with_stdlib_json(self):
        storage = RedisStorage(redis=AsyncMock())
        assert storage._raw_reads
        assert storage._raw_writes
        custom = RedisStorage(redis=AsyncMock(), json_loads=MagicMock(), json_dumps=MagicMock())
        assert not custom._raw_reads
        assert not custom._raw_writes

    async def test_set_data_raw(self):
        redis_mock = AsyncMock()
        json_dumps = MagicMock()
        storage = RedisStorage(redis=redis_mock, json_dumps=json_dumps, data_ttl=10)
        redis_key = storage.key_builder.build(STORAGE_KEY, "data")
        await storage._set_data_raw(key=STORAGE_KEY, data=b'{"a":1}')
        redis_mock.set.assert_called_once_with(redis_key, b'{"a":1}', ex=10)
        await storage._set_data_raw(key=STORAGE_KEY, data=b"{}")
        redis_mock.delete.assert_called_once_with(redis_key)
        json_dumps.assert_not_called()


class TestRedisEventIsolationLockMock:
    async def test_lock(self):
        redis_mock = MagicMock()
        lock_cm = AsyncMock()
        redis_mock.lock.return_value = lock_cm

        isolation = RedisEventIsolation(redis=redis_mock)
        async with isolation.lock(key=STORAGE_KEY):
            pass

        redis_mock.lock.assert_called_once()


def pipeline_mock(results=()):
    """A redis mock whose pipeline() records the queued commands and returns ``results``."""
    pipe = MagicMock()
    pipe.execute = AsyncMock(return_value=list(results))
    redis_mock = MagicMock()
    redis_mock.pipeline.return_value.__aenter__ = AsyncMock(return_value=pipe)
    redis_mock.pipeline.return_value.__aexit__ = AsyncMock(return_value=None)
    return redis_mock, pipe


KEY2 = StorageKey(bot_id=1, chat_id=2, user_id=2)


class TestRedisStoragePipelines:
    async def test_get_records_one_pipeline(self):
        redis_mock, pipe = pipeline_mock([b"s1", b'{"a": 1}', None, None, "s1", '{"a": 1}'])
        json_loads = MagicMock(side_effect=json.loads)
        storage = RedisStorage(redis=redis_mock, json_loads=json_loads)
        build = storage.key_builder.build

        records = await storage.get_records(STORAGE_KEY, KEY2, STORAGE_KEY)

        assert records == [
            StorageRecord(state="s1", data={"a": 1}),
            StorageRecord(),
            StorageRecord(state="s1", data={"a": 1}),
        ]
        assert records[0].data is not records[2].data
        redis_mock.pipeline.assert_called_once_with(transaction=False)
        assert pipe.get.call_args_list == [
            call(build(STORAGE_KEY, "state")),
            call(build(STORAGE_KEY, "data")),
            call(build(KEY2, "state")),
            call(build(KEY2, "data")),
            call(build(STORAGE_KEY, "state")),
            call(build(STORAGE_KEY, "data")),
        ]
        pipe.execute.assert_awaited_once()
        assert json_loads.call_count == 2  # once per stored data part

    async def test_get_records_no_keys(self):
        redis_mock, _ = pipeline_mock()
        assert await RedisStorage(redis=redis_mock).get_records() == []
        redis_mock.pipeline.assert_not_called()

    async def test_apply_writes_one_pipeline(self):
        redis_mock, pipe = pipeline_mock()
        json_dumps = MagicMock(return_value="<dumped>")
        storage = RedisStorage(redis=redis_mock, json_dumps=json_dumps, state_ttl=5, data_ttl=7)
        build = storage.key_builder.build

        await storage.apply_writes(
            StorageWrite(STORAGE_KEY, state=State("b", group_name="G"), data={"x": 1}),
            StorageWrite(KEY2, state=None, data={}),
            StorageWrite(KEY2, state="c"),
            StorageWrite(STORAGE_KEY),
        )

        redis_mock.pipeline.assert_called_once_with(transaction=False)
        assert pipe.method_calls[:-1] == [
            call.set(build(STORAGE_KEY, "state"), "G:b", ex=5),
            call.set(build(STORAGE_KEY, "data"), "<dumped>", ex=7),
            call.delete(build(KEY2, "state")),
            call.delete(build(KEY2, "data")),
            call.set(build(KEY2, "state"), "c", ex=5),
        ]
        pipe.execute.assert_awaited_once()
        json_dumps.assert_called_once_with({"x": 1})  # once per non-empty data part

    @pytest.mark.parametrize("writes", [(), (StorageWrite(STORAGE_KEY),)])
    async def test_apply_writes_nothing_to_send(self, writes):
        redis_mock, _ = pipeline_mock()
        await RedisStorage(redis=redis_mock).apply_writes(*writes)
        redis_mock.pipeline.assert_not_called()

    async def test_apply_writes_invalid_sends_nothing(self):
        redis_mock, _ = pipeline_mock()
        storage = RedisStorage(redis=redis_mock)
        with pytest.raises(DataNotDictLikeError):
            await storage.apply_writes(
                StorageWrite(STORAGE_KEY, state="a", data={"x": 1}),
                StorageWrite(KEY2, data=()),  # type: ignore[arg-type]
            )
        redis_mock.pipeline.assert_not_called()

    async def test_close_cluster(self):
        cluster = MagicMock(spec=RedisCluster)
        cluster.aclose = AsyncMock()
        await RedisStorage(redis=cluster).close()
        cluster.aclose.assert_awaited_once_with()


SECOND_LOOP = (
    "is used from a second event loop: one storage per event loop; "
    "multi-Runner/sharded deployments with Redis are unsupported in 4.0"
)


def in_second_loop(coro_factory):
    return asyncio.to_thread(asyncio.run, coro_factory())


class TestSingleLoop:
    @pytest.mark.parametrize(
        "call_storage",
        [
            lambda s: s.set_state(STORAGE_KEY, "a"),
            lambda s: s.get_state(STORAGE_KEY),
            lambda s: s.set_data(STORAGE_KEY, {"a": 1}),
            lambda s: s.get_data(STORAGE_KEY),
            lambda s: s.get_records(STORAGE_KEY),
            lambda s: s.apply_writes(StorageWrite(STORAGE_KEY, state="a")),
            lambda s: s._get_data_raw(STORAGE_KEY),
            lambda s: s._set_data_raw(STORAGE_KEY, b"{}"),
        ],
    )
    async def test_storage(self, call_storage):
        redis_mock, _ = pipeline_mock([None, None])
        redis_mock.get = AsyncMock(return_value=None)
        redis_mock.set = AsyncMock()
        redis_mock.delete = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        assert (
            redis_mock not in redis_storage_module._CLIENT_LOOPS
        )  # bound on first use, not at construction

        await call_storage(storage)
        await call_storage(storage)  # the same loop again is fine
        with pytest.raises(RuntimeError, match=f"^RedisStorage {SECOND_LOOP}$"):
            await in_second_loop(lambda: call_storage(storage))

    async def test_close_releases_the_binding(self):
        storage = RedisStorage(redis=AsyncMock())
        await in_second_loop(lambda: storage.get_state(STORAGE_KEY))
        await in_second_loop(storage.close)
        await storage.get_state(STORAGE_KEY)  # a closed storage is reusable from a new loop

    async def test_isolation_shares_the_storage_binding(self):
        redis_mock = MagicMock()
        redis_mock.get = AsyncMock(return_value=None)
        redis_mock.lock.return_value = AsyncMock()
        storage = RedisStorage(redis=redis_mock)
        isolation = storage.create_isolation()
        await storage.get_state(STORAGE_KEY)

        async def lock():
            async with isolation.lock(key=STORAGE_KEY):
                pass

        with pytest.raises(RuntimeError, match=f"^RedisEventIsolation {SECOND_LOOP}$"):
            await in_second_loop(lock)

    async def test_close_is_not_checked(self):
        storage = RedisStorage(redis=AsyncMock())
        await storage.get_state(STORAGE_KEY)
        await in_second_loop(storage.close)

    async def test_isolation(self):
        redis_mock = MagicMock()
        redis_mock.lock.return_value = AsyncMock()
        isolation = RedisEventIsolation(redis=redis_mock)

        async def lock():
            async with isolation.lock(key=STORAGE_KEY):
                pass

        await lock()
        with pytest.raises(RuntimeError, match=f"^RedisEventIsolation {SECOND_LOOP}$"):
            await in_second_loop(lock)
        assert redis_mock.lock.call_count == 1  # the second loop never reached redis


async def test_get_records_copies_decoded_data():
    shared = {"x": 1}
    redis_mock, _ = pipeline_mock([None, b"{}", None, b"{}"])
    storage = RedisStorage(redis=redis_mock, json_loads=lambda _: shared)  # a decoder that reuses
    first, second = await storage.get_records(STORAGE_KEY, STORAGE_KEY)
    first.data["x"] = 99
    assert second.data == {"x": 1}
    assert shared == {"x": 1}


async def test_subclass_overrides_use_the_fallback():
    class Prefixed(RedisStorage):
        async def get_state(self, key):
            return "p:" + str(await super().get_state(key))

        async def set_data(self, key, data):
            await super().set_data(key, {"wrapped": data})

    redis_mock = AsyncMock()
    redis_mock.get.return_value = None
    storage = Prefixed(redis=redis_mock)
    assert await storage.get_records(STORAGE_KEY) == [StorageRecord(state="p:None")]
    await storage.apply_writes(StorageWrite(STORAGE_KEY, data={"a": 1}))
    redis_mock.set.assert_awaited_once_with(
        storage.key_builder.build(STORAGE_KEY, "data"), '{"wrapped": {"a": 1}}', ex=None
    )
    redis_mock.pipeline.assert_not_called()

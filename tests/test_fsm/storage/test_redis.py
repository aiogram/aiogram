"""RedisStorage against a live server (``--redis``) and cluster (``--redis-cluster``)."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest
from redis.asyncio.cluster import RedisCluster
from redis.asyncio.connection import AbstractConnection

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.scene import Scene, SceneRegistry, ScenesManager
from aiogram.fsm.storage.base import DefaultKeyBuilder, StorageKey, StorageRecord, StorageWrite
from aiogram.fsm.storage.memory import MemoryStorageRecord
from aiogram.fsm.storage.redis import RedisStorage

KEY2 = StorageKey(bot_id=42, chat_id=1000, user_id=1000)


class RoundTrips:
    count = 0


@contextmanager
def count_round_trips() -> Iterator[RoundTrips]:
    """Counts packets sent to the server: a command, or a whole pipeline, is one send.

    Use it on a warm client (the first command of a new connection also sends the handshake).
    """
    counter = RoundTrips()
    send = AbstractConnection.send_packed_command

    async def counting(self, *args, **kwargs):
        counter.count += 1
        return await send(self, *args, **kwargs)

    with patch.object(AbstractConnection, "send_packed_command", counting):
        yield counter


class TestRedisStorage:
    async def test_one_round_trip(self, redis_storage: RedisStorage, storage_key: StorageKey):
        with count_round_trips() as trips:
            await redis_storage.apply_writes(
                StorageWrite(storage_key, state="a", data={"x": 1}),
                StorageWrite(KEY2, state="b", data={"y": 2}),
            )
        assert trips.count == 1

        with count_round_trips() as trips:
            records = await redis_storage.get_records(storage_key, KEY2)
        assert trips.count == 1
        assert records == [
            StorageRecord(state="a", data={"x": 1}),
            StorageRecord(state="b", data={"y": 2}),
        ]

        with count_round_trips() as trips:
            await redis_storage.get_records(storage_key)
        assert trips.count == 1

    async def test_3x_layout_written(self, redis_storage: RedisStorage, storage_key: StorageKey):
        storage = RedisStorage(redis=redis_storage.redis, state_ttl=100, data_ttl=200)
        await storage.apply_writes(StorageWrite(storage_key, state="G:s", data={"a": [1, "б"]}))

        prefix = f"fsm:{storage_key.chat_id}:{storage_key.user_id}"  # the 3.x DefaultKeyBuilder
        redis = redis_storage.redis
        assert await redis.get(f"{prefix}:state") == b"G:s"
        assert await redis.get(f"{prefix}:data") == json.dumps({"a": [1, "б"]}).encode()
        assert 0 < await redis.ttl(f"{prefix}:state") <= 100
        assert 100 < await redis.ttl(f"{prefix}:data") <= 200

        await storage.apply_writes(StorageWrite(storage_key, state=None, data={}))
        assert await redis.exists(f"{prefix}:state", f"{prefix}:data") == 0

    async def test_3x_layout_read(self, redis_storage: RedisStorage, storage_key: StorageKey):
        prefix = f"fsm:{storage_key.chat_id}:{storage_key.user_id}"
        await redis_storage.redis.set(f"{prefix}:state", b"G:s")
        await redis_storage.redis.set(f"{prefix}:data", b'{"a": [1, "\\u0431"]}')
        assert await redis_storage.get_records(storage_key) == [
            StorageRecord(state="G:s", data={"a": [1, "б"]})
        ]

    async def test_codec_output_stored_as_is(
        self,
        redis_storage: RedisStorage,
        storage_key: StorageKey,
    ):
        storage = RedisStorage(
            redis=redis_storage.redis,
            json_dumps=lambda data: "custom:" + json.dumps(data),
            json_loads=lambda text: {"loaded": text},
        )
        await storage.apply_writes(StorageWrite(storage_key, data={"a": 1}))
        raw = await redis_storage.redis.get(storage.key_builder.build(storage_key, "data"))
        assert raw == b'custom:{"a": 1}'
        (record,) = await storage.get_records(storage_key)
        assert record.data == {"loaded": 'custom:{"a": 1}'}


@pytest.fixture()
async def cluster_storage(request):
    url = request.config.getoption("--redis-cluster")
    if url is None:
        pytest.skip('Need "--redis-cluster" option with a redis cluster node URI to run')
    storage = RedisStorage(redis=RedisCluster.from_url(url))
    try:
        yield storage
    finally:
        await storage.redis.flushall(target_nodes=RedisCluster.PRIMARIES)
        await storage.close()


# redis-py 7.4's own RedisCluster passes the deprecated `lib_name` to its connections
@pytest.mark.filterwarnings(
    "ignore:Call to '__init__' function with deprecated usage:DeprecationWarning"
)
async def test_cluster(cluster_storage: RedisStorage, storage_key: StorageKey):
    keys = [StorageKey(bot_id=42, chat_id=i, user_id=i) for i in range(1, 9)]  # several slots
    await cluster_storage.apply_writes(
        *(StorageWrite(key, state=f"s{i}", data={"i": i}) for i, key in enumerate(keys))
    )
    assert await cluster_storage.get_records(*keys) == [
        StorageRecord(state=f"s{i}", data={"i": i}) for i in range(len(keys))
    ]

    await cluster_storage.set_state(storage_key, "one")
    await cluster_storage.update_data(storage_key, {"a": 1})
    assert await cluster_storage.get_state(storage_key) == "one"
    assert await cluster_storage.get_data(storage_key) == {"a": 1}

    async with cluster_storage.create_isolation().lock(storage_key):
        await cluster_storage.apply_writes(StorageWrite(storage_key, state=None, data={}))
    assert await cluster_storage.get_records(storage_key) == [StorageRecord()]


async def test_scene_goto_round_trips(redis_storage: RedisStorage, storage_key: StorageKey):
    """F-13: a scene ``goto`` reads with one pipeline and writes with one (3.x: about 5)."""
    storage = RedisStorage(redis_storage.redis, key_builder=DefaultKeyBuilder(with_destiny=True))

    class A(Scene, state="a"):
        pass

    class B(Scene, state="b"):
        pass

    registry = SceneRegistry(Router())
    registry.add(A, B)
    manager = ScenesManager(
        registry,
        update_type="message",
        event=AsyncMock(),
        state=FSMContext(storage=storage, key=storage_key),
        data={},
    )
    await manager.enter(A)
    await manager.state.update_data(x=1)
    scene = await manager._get_scene(A)

    with count_round_trips() as trips:
        await scene.wizard.goto(B)

    assert trips.count == 2
    assert await manager.state.get_state() == "b"
    assert await manager.state.get_data() == {"x": 1}
    assert await manager.history.all() == [MemoryStorageRecord(state="a", data={"x": 1})]

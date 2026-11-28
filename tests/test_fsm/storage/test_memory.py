from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage


class TestMemoryStorage:
    async def test_reads_do_not_create_records(self):
        storage = MemoryStorage()
        for i in range(1000):
            key = StorageKey(bot_id=1, chat_id=i, user_id=i)
            assert await storage.get_state(key) is None
            assert await storage.get_data(key) == {}
            assert await storage.get_value(key, "foo") is None
            assert await storage.get_value(key, "foo", "bar") == "bar"
        assert len(storage.storage) == 0

    async def test_get_data_returns_copy(self):
        storage = MemoryStorage()
        key = StorageKey(bot_id=1, chat_id=1, user_id=1)
        await storage.set_data(key, {"foo": "bar"})
        (await storage.get_data(key))["foo"] = "changed"
        assert await storage.get_data(key) == {"foo": "bar"}

    async def test_writes_create_records(self):
        storage = MemoryStorage()
        key = StorageKey(bot_id=1, chat_id=1, user_id=1)
        await storage.set_state(key, "state")
        assert await storage.get_state(key) == "state"
        assert len(storage.storage) == 1

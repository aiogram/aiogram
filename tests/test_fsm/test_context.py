import pytest

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey, StorageRecord
from aiogram.fsm.storage.memory import MemoryStorage, MemoryStorageRecord
from tests.mocked_bot import MockedBot


@pytest.fixture()
def state(bot: MockedBot):
    storage = MemoryStorage()
    key = StorageKey(user_id=42, chat_id=-42, bot_id=bot.id)
    storage.storage[key] = MemoryStorageRecord(state="test", data={"foo": "bar"})
    return FSMContext(storage=storage, key=key)


class TestFSMContext:
    async def test_address_mapping(self, bot: MockedBot):
        storage = MemoryStorage()
        storage.storage[StorageKey(chat_id=-42, user_id=42, bot_id=bot.id)] = MemoryStorageRecord(
            state="test", data={"foo": "bar"}
        )
        state = FSMContext(storage=storage, key=StorageKey(chat_id=-42, user_id=42, bot_id=bot.id))
        state2 = FSMContext(storage=storage, key=StorageKey(chat_id=42, user_id=42, bot_id=bot.id))
        state3 = FSMContext(storage=storage, key=StorageKey(chat_id=69, user_id=69, bot_id=bot.id))

        assert await state.get_state() == "test"
        assert await state2.get_state() is None
        assert await state3.get_state() is None

        assert await state.get_data() == {"foo": "bar"}
        assert await state2.get_data() == {}
        assert await state3.get_data() == {}

        assert await state.get_value("foo") == "bar"
        assert await state2.get_value("foo") is None
        assert await state3.get_value("foo", "baz") == "baz"

        await state2.set_state("experiments")
        assert await state.get_state() == "test"
        assert await state3.get_state() is None

        await state3.set_data({"key": "value"})
        assert await state2.get_data() == {}

        await state.update_data({"key": "value"})
        assert await state.get_data() == {"foo": "bar", "key": "value"}

        await state.clear()
        assert await state.get_state() is None
        assert await state.get_data() == {}

        assert await state2.get_state() == "experiments"

    async def test_get_record(self, state: FSMContext):
        assert await state.get_record() == StorageRecord(state="test", data={"foo": "bar"})

    async def test_release_isolation_without_a_scope_is_a_noop(self, state: FSMContext):
        assert state.scope is None
        async with state.release_isolation():
            assert await state.get_state() == "test"

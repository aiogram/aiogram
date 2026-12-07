import asyncio
from unittest.mock import ANY, AsyncMock, MagicMock, call, patch

import pytest
from pymongo import DeleteOne, UpdateOne

from aiogram import Router
from aiogram.exceptions import DataNotDictLikeError, InvalidDataKeyError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.scene import Scene, SceneRegistry, ScenesManager
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import DefaultKeyBuilder, StorageKey, StorageRecord, StorageWrite
from aiogram.fsm.storage.pymongo import PyMongoStorage

STORAGE_KEY = StorageKey(bot_id=1, chat_id=1, user_id=1)
OTHER_KEY = StorageKey(bot_id=1, chat_id=2, user_id=2)
INVALID_KEYS = ["a.b", "$x", "", 1]


def _make_storage() -> PyMongoStorage:
    client_mock = MagicMock()
    storage = PyMongoStorage(client=client_mock)
    storage._collection = AsyncMock()
    return storage


class TestPyMongoStorageMock:
    def test_init_defaults(self):
        client_mock = MagicMock()
        storage = PyMongoStorage(client=client_mock)
        assert storage._client is client_mock
        assert storage._key_builder is not None

    def test_from_url(self):
        with patch("aiogram.fsm.storage.pymongo.AsyncMongoClient") as mock_client:
            storage = PyMongoStorage.from_url("mongodb://localhost:27017")
            assert isinstance(storage, PyMongoStorage)
            mock_client.assert_called_once()

    async def test_close(self):
        client_mock = AsyncMock()
        storage = PyMongoStorage(client=client_mock)
        await storage.close()
        client_mock.close.assert_called_once()

    def test_resolve_state_none(self):
        storage = _make_storage()
        assert storage.resolve_state(None) is None

    def test_resolve_state_state_object(self):
        storage = _make_storage()
        state = State(state="my_state")
        assert storage.resolve_state(state) == state.state

    def test_resolve_state_string(self):
        storage = _make_storage()
        assert storage.resolve_state("some_state") == "some_state"

    async def test_set_state_none_doc_has_other_data(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = {"data": "x"}
        await storage.set_state(key=STORAGE_KEY, state=None)
        storage._collection.find_one_and_update.assert_called_once()
        storage._collection.delete_one.assert_not_called()

    async def test_set_state_none_empty_result_deletes_doc(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = {}
        await storage.set_state(key=STORAGE_KEY, state=None)
        storage._collection.delete_one.assert_called_once()

    async def test_set_state_value(self):
        storage = _make_storage()
        await storage.set_state(key=STORAGE_KEY, state="active")
        storage._collection.update_one.assert_called_once()

    async def test_get_state_no_document(self):
        storage = _make_storage()
        storage._collection.find_one.return_value = None
        result = await storage.get_state(key=STORAGE_KEY)
        assert result is None

    async def test_get_state_with_value(self):
        storage = _make_storage()
        storage._collection.find_one.return_value = {"state": "active"}
        result = await storage.get_state(key=STORAGE_KEY)
        assert result == "active"

    async def test_set_data_invalid_type(self):
        storage = _make_storage()
        with pytest.raises(DataNotDictLikeError):
            await storage.set_data(key=STORAGE_KEY, data=())  # type: ignore[arg-type]

    async def test_set_data_empty_doc_has_other_data(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = {"state": "x"}
        await storage.set_data(key=STORAGE_KEY, data={})
        storage._collection.find_one_and_update.assert_called_once()
        storage._collection.delete_one.assert_not_called()

    async def test_set_data_empty_deletes_doc(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = {}
        await storage.set_data(key=STORAGE_KEY, data={})
        storage._collection.delete_one.assert_called_once()

    async def test_set_data_non_empty(self):
        storage = _make_storage()
        await storage.set_data(key=STORAGE_KEY, data={"foo": "bar"})
        storage._collection.update_one.assert_called_once()

    async def test_get_data_no_document(self):
        storage = _make_storage()
        storage._collection.find_one.return_value = None
        result = await storage.get_data(key=STORAGE_KEY)
        assert result == {}

    async def test_get_data_with_data(self):
        storage = _make_storage()
        storage._collection.find_one.return_value = {"data": {"foo": "bar"}}
        result = await storage.get_data(key=STORAGE_KEY)
        assert result == {"foo": "bar"}

    async def test_update_data_returns_data(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = {"data": {"foo": "bar"}}
        result = await storage.update_data(key=STORAGE_KEY, data={"foo": "bar"})
        assert result == {"foo": "bar"}

    async def test_update_data_none_result_deletes_doc(self):
        storage = _make_storage()
        storage._collection.find_one_and_update.return_value = None
        result = await storage.update_data(key=STORAGE_KEY, data={"foo": "bar"})
        assert result == {}
        storage._collection.delete_one.assert_called_once()

    @pytest.mark.parametrize("bad_key", INVALID_KEYS)
    async def test_update_data_rejects_key(self, bad_key):
        storage = _make_storage()
        with pytest.raises(InvalidDataKeyError, match=repr(bad_key).replace("$", r"\$")) as exc:
            await storage.update_data(key=STORAGE_KEY, data={"ok": 1, bad_key: 1})
        assert isinstance(exc.value, ValueError)
        assert storage._collection.mock_calls == []

    @pytest.mark.parametrize("bad_key", INVALID_KEYS)
    async def test_set_data_rejects_key(self, bad_key):
        storage = _make_storage()
        with pytest.raises(InvalidDataKeyError, match=repr(bad_key).replace("$", r"\$")):
            await storage.set_data(key=STORAGE_KEY, data={bad_key: 1})
        assert storage._collection.mock_calls == []

    @pytest.mark.parametrize("bad_key", INVALID_KEYS)
    async def test_apply_writes_rejects_key_before_writing(self, bad_key):
        storage = _make_storage()
        with pytest.raises(InvalidDataKeyError):
            await storage.apply_writes(
                StorageWrite(OTHER_KEY, state="a", data={"fine": 1}),
                StorageWrite(STORAGE_KEY, data={bad_key: 1}),
            )
        assert storage._collection.mock_calls == []

    async def test_apply_writes_rejects_non_dict(self):
        storage = _make_storage()
        with pytest.raises(DataNotDictLikeError):
            await storage.apply_writes(StorageWrite(STORAGE_KEY, data=()))  # type: ignore[arg-type]
        assert storage._collection.mock_calls == []

    async def test_nested_keys_are_not_checked(self):
        storage = _make_storage()
        await storage.set_data(key=STORAGE_KEY, data={"a": {"b.c": 1, "$d": 2}})
        storage._collection.update_one.assert_called_once()

    async def test_get_records_one_find(self):
        storage = _make_storage()
        cursor = MagicMock()
        cursor.to_list = AsyncMock(
            return_value=[{"_id": "fsm:1:1", "state": "s", "data": {"x": [1]}}]
        )
        storage._collection.find = MagicMock(return_value=cursor)

        records = await storage.get_records(STORAGE_KEY, OTHER_KEY, STORAGE_KEY)

        storage._collection.find.assert_called_once()
        (query,), _ = storage._collection.find.call_args
        assert sorted(query["_id"]["$in"]) == ["fsm:1:1", "fsm:2:2"]
        assert records == [
            StorageRecord(state="s", data={"x": [1]}),
            StorageRecord(),
            StorageRecord(state="s", data={"x": [1]}),
        ]
        records[0].data["x"].append(2)
        assert records[2].data == {"x": [1]}

    async def test_get_records_no_keys(self):
        storage = _make_storage()
        assert await storage.get_records() == []
        assert storage._collection.mock_calls == []

    async def test_apply_writes_one_bulk_write(self):
        storage = _make_storage()
        await storage.apply_writes(
            StorageWrite(STORAGE_KEY, state=State("b", group_name="G"), data={"x": 1}),
            StorageWrite(OTHER_KEY, state=None, data={}),
            StorageWrite(STORAGE_KEY, state=None),
        )
        storage._collection.bulk_write.assert_called_once()
        (operations,), kwargs = storage._collection.bulk_write.call_args
        assert kwargs == {"ordered": True}
        only_id = {"$eq": [{"$size": {"$objectToArray": "$$ROOT"}}, 1]}
        empty_1 = {"_id": "fsm:1:1", "$expr": only_id}
        empty_2 = {"_id": "fsm:2:2", "$expr": only_id}
        assert operations == [
            UpdateOne({"_id": "fsm:1:1"}, {"$set": {"state": "G:b"}}, upsert=True),
            UpdateOne({"_id": "fsm:1:1"}, {"$set": {"data": {"x": 1}}}, upsert=True),
            UpdateOne({"_id": "fsm:2:2"}, {"$unset": {"state": 1}}),
            UpdateOne({"_id": "fsm:2:2"}, {"$unset": {"data": 1}}),
            DeleteOne(empty_2),
            UpdateOne({"_id": "fsm:1:1"}, {"$unset": {"state": 1}}),
            DeleteOne(empty_1),
        ]

    async def test_apply_writes_nothing(self):
        storage = _make_storage()
        await storage.apply_writes(StorageWrite(STORAGE_KEY))
        await storage.apply_writes()
        storage._collection.bulk_write.assert_not_called()


def test_second_loop_raises():
    storage = _make_storage()
    storage._collection.find_one.return_value = None
    asyncio.run(storage.get_state(key=STORAGE_KEY))
    with pytest.raises(RuntimeError, match="PyMongoStorage is bound to the event loop") as exc:
        asyncio.run(storage.get_state(key=STORAGE_KEY))
    assert "one storage per event loop" in str(exc.value)
    assert storage._collection.find_one.call_count == 1


async def test_same_loop_reuses_binding():
    storage = _make_storage()
    storage._collection.find_one.return_value = None
    await storage.get_state(key=STORAGE_KEY)
    await storage.get_data(key=STORAGE_KEY)
    assert storage._loop is asyncio.get_running_loop()


def test_close_from_another_loop():
    client_mock = AsyncMock()
    storage = PyMongoStorage(client=client_mock)
    storage._collection = AsyncMock()
    storage._collection.find_one.return_value = None
    asyncio.run(storage.get_state(key=STORAGE_KEY))
    asyncio.run(storage.close())
    client_mock.close.assert_called_once()


async def test_scene_goto_one_find_one_bulk_write():
    """F-13: a scene ``goto`` reads with one ``find`` and writes with one ``bulk_write``."""
    storage = PyMongoStorage(client=MagicMock(), key_builder=DefaultKeyBuilder(with_destiny=True))
    storage._collection = AsyncMock()
    storage._collection.find = MagicMock(
        return_value=MagicMock(to_list=AsyncMock(return_value=[]))
    )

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
        state=FSMContext(storage=storage, key=STORAGE_KEY),
        data={},
    )
    scene = await manager._get_scene(A)

    await scene.wizard.goto(B)

    storage._collection.find.assert_called_once()
    storage._collection.bulk_write.assert_called_once()
    assert storage._collection.mock_calls[-1] == call.bulk_write(ANY, ordered=True)

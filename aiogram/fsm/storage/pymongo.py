import asyncio
import copy
from collections.abc import Mapping
from typing import Any, cast

from pymongo import AsyncMongoClient, DeleteOne, UpdateOne

from aiogram.exceptions import DataNotDictLikeError, InvalidDataKeyError
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import (
    UNCHANGED,
    BaseStorage,
    DefaultKeyBuilder,
    KeyBuilder,
    StateType,
    StorageKey,
    StorageRecord,
    StorageWrite,
)


def _check_data_keys(data: Mapping[Any, Any]) -> None:
    for key in data:
        if not isinstance(key, str) or not key or "." in key or key.startswith("$"):
            msg = (
                f"Invalid FSM data key {key!r}: top-level data keys must be non-empty strings "
                f"that contain no '.' and do not start with '$'"
            )
            raise InvalidDataKeyError(msg)


class PyMongoStorage(BaseStorage):
    """
    MongoDB storage requires the :code:`pymongo` package (:code:`pip install pymongo`).

    Top-level data keys must be non-empty strings that contain no :code:`.` and do not
    start with :code:`$`, because MongoDB reads such a key as a field path or an operator:
    :meth:`set_data`, :meth:`update_data` and :meth:`apply_writes` raise
    :class:`~aiogram.exceptions.InvalidDataKeyError` naming the key and write nothing.
    Nested keys follow MongoDB's own rules.

    :meth:`get_records` reads all keys with one :code:`find`, and :meth:`apply_writes`
    sends one ordered :code:`bulk_write`: one round trip each. The bulk write is not
    atomic across documents; updates of one FSM key are serialised by event isolation.

    The storage is bound to the event loop it is first used on: a call from another
    running loop raises :class:`RuntimeError`.
    """

    def __init__(
        self,
        client: AsyncMongoClient[Any],
        key_builder: KeyBuilder | None = None,
        db_name: str = "aiogram_fsm",
        collection_name: str = "states_and_data",
    ) -> None:
        """
        :param client: instance of AsyncMongoClient
        :param key_builder: builder that helps to convert contextual key to string
        :param db_name: name of the MongoDB database for FSM
        :param collection_name: name of the collection for storing FSM states and data
        """
        if key_builder is None:
            key_builder = DefaultKeyBuilder()
        self._client = client
        self._database = self._client[db_name]
        self._collection = self._database[collection_name]
        self._key_builder = key_builder
        self._loop: asyncio.AbstractEventLoop | None = None

    def _check_loop(self) -> None:
        loop = asyncio.get_running_loop()
        # ponytail: unlocked first bind; two loops racing the very first call can both pass,
        # pymongo's own loop check still catches the loser on its next I/O.
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            msg = (
                f"{type(self).__name__} is bound to the event loop it was first used on: "
                f"one storage per event loop; multi-Runner/sharded deployments with Mongo "
                f"are unsupported in 4.0"
            )
            raise RuntimeError(msg)

    @classmethod
    def from_url(
        cls,
        url: str,
        connection_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> "PyMongoStorage":
        """
        Create an instance of :class:`PyMongoStorage` with the specified connection url

        :param url: the connection url (i.e. :code:`mongodb://user:password@host:port`)
        :param connection_kwargs: see :code:`pymongo` docs
        :param kwargs: arguments passed to :class:`PyMongoStorage`
        :return: an instance of :class:`PyMongoStorage`
        """
        if connection_kwargs is None:
            connection_kwargs = {}
        client: AsyncMongoClient[Any] = AsyncMongoClient(url, **connection_kwargs)
        return cls(client=client, **kwargs)

    async def close(self) -> None:
        """Cleanup client resources and disconnect from MongoDB."""
        self._check_loop()
        return await self._client.close()

    def resolve_state(self, value: StateType) -> str | None:
        if value is None:
            return None
        if isinstance(value, State):
            return value.state
        return str(value)

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        self._check_loop()
        document_id = self._key_builder.build(key)
        if state is None:
            updated = await self._collection.find_one_and_update(
                filter={"_id": document_id},
                update={"$unset": {"state": 1}},
                projection={"_id": 0},
                return_document=True,
            )
            if updated == {}:
                await self._collection.delete_one({"_id": document_id})
        else:
            await self._collection.update_one(
                filter={"_id": document_id},
                update={"$set": {"state": self.resolve_state(state)}},
                upsert=True,
            )

    async def get_state(self, key: StorageKey) -> str | None:
        self._check_loop()
        document_id = self._key_builder.build(key)
        document = await self._collection.find_one({"_id": document_id})
        if document is None:
            return None
        return cast(str | None, document.get("state"))

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        if not isinstance(data, dict):
            msg = f"Data must be a dict or dict-like object, got {type(data).__name__}"
            raise DataNotDictLikeError(msg)
        _check_data_keys(data)
        self._check_loop()

        document_id = self._key_builder.build(key)
        if not data:
            updated = await self._collection.find_one_and_update(
                filter={"_id": document_id},
                update={"$unset": {"data": 1}},
                projection={"_id": 0},
                return_document=True,
            )
            if updated == {}:
                await self._collection.delete_one({"_id": document_id})
        else:
            await self._collection.update_one(
                filter={"_id": document_id},
                update={"$set": {"data": data}},
                upsert=True,
            )

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        self._check_loop()
        document_id = self._key_builder.build(key)
        document = await self._collection.find_one({"_id": document_id})
        if document is None or not document.get("data"):
            return {}
        return cast(dict[str, Any], document["data"])

    async def update_data(self, key: StorageKey, data: Mapping[str, Any]) -> dict[str, Any]:
        _check_data_keys(data)
        self._check_loop()
        document_id = self._key_builder.build(key)
        update_with = {f"data.{key}": value for key, value in data.items()}
        update_result = await self._collection.find_one_and_update(
            filter={"_id": document_id},
            update={"$set": update_with},
            upsert=True,
            return_document=True,
            projection={"_id": 0},
        )
        if not update_result:
            await self._collection.delete_one({"_id": document_id})
            return {}
        return cast(dict[str, Any], update_result.get("data", {}))

    async def get_records(self, *keys: StorageKey) -> list[StorageRecord]:
        self._check_loop()
        if not keys:
            return []
        ids = [self._key_builder.build(key) for key in keys]
        documents = {
            document["_id"]: document
            for document in await self._collection.find({"_id": {"$in": list(set(ids))}}).to_list()
        }
        records = []
        for document_id in ids:
            document = documents.get(document_id, {})
            records.append(
                StorageRecord(
                    state=document.get("state"),
                    # each record owns its data, also for a key passed twice
                    data=copy.deepcopy(document.get("data") or {}),
                )
            )
        return records

    async def apply_writes(self, *writes: StorageWrite) -> None:
        for write in writes:
            if write.data is not UNCHANGED:
                if not isinstance(write.data, dict):
                    msg = (
                        f"Data must be a dict or dict-like object, got {type(write.data).__name__}"
                    )
                    raise DataNotDictLikeError(msg)
                _check_data_keys(write.data)
        self._check_loop()

        operations: list[UpdateOne | DeleteOne] = []
        for write in writes:
            document_id = self._key_builder.build(write.key)
            cleared = False
            if write.state is not UNCHANGED:
                if write.state is None:
                    operations.append(UpdateOne({"_id": document_id}, {"$unset": {"state": 1}}))
                    cleared = True
                else:
                    operations.append(
                        UpdateOne(
                            {"_id": document_id},
                            {"$set": {"state": self.resolve_state(write.state)}},
                            upsert=True,
                        )
                    )
            if write.data is not UNCHANGED:
                if not write.data:
                    operations.append(UpdateOne({"_id": document_id}, {"$unset": {"data": 1}}))
                    cleared = True
                else:
                    operations.append(
                        UpdateOne(
                            {"_id": document_id}, {"$set": {"data": write.data}}, upsert=True
                        )
                    )
            if cleared:
                # the empty-document cleanup of set_state(None) / set_data({})
                operations.append(
                    DeleteOne(
                        {
                            "_id": document_id,
                            "state": {"$exists": False},
                            "data": {"$exists": False},
                        }
                    )
                )
        if operations:
            await self._collection.bulk_write(operations, ordered=True)

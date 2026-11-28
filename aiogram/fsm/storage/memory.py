from asyncio import Lock
from collections import defaultdict
from collections.abc import AsyncGenerator, Hashable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from copy import copy
from dataclasses import dataclass, field
from typing import Any, overload

from aiogram.exceptions import DataNotDictLikeError
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import (
    BaseEventIsolation,
    BaseStorage,
    StateType,
    StorageKey,
)


@dataclass
class MemoryStorageRecord:
    data: dict[str, Any] = field(default_factory=dict)
    state: str | None = None


class MemoryStorage(BaseStorage):
    """
    Default FSM storage; uses a regular :class:`dict` to store data and
    does not persist it across restarts.

    .. warning::

        This storage is not recommended for production use, as all data is lost
        when the bot restarts
    """

    def __init__(self) -> None:
        self.storage: defaultdict[StorageKey, MemoryStorageRecord] = defaultdict(
            MemoryStorageRecord,
        )

    async def close(self) -> None:
        pass

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        self.storage[key].state = state.state if isinstance(state, State) else state

    async def get_state(self, key: StorageKey) -> str | None:
        record = self.storage.get(key)
        return record.state if record else None

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        if not isinstance(data, dict):
            msg = f"Data must be a dict or dict-like object, got {type(data).__name__}"
            raise DataNotDictLikeError(msg)
        self.storage[key].data = data.copy()

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        record = self.storage.get(key)
        return record.data.copy() if record else {}

    @overload
    async def get_value(self, storage_key: StorageKey, dict_key: str) -> Any | None: ...

    @overload
    async def get_value(self, storage_key: StorageKey, dict_key: str, default: Any) -> Any: ...

    async def get_value(
        self,
        storage_key: StorageKey,
        dict_key: str,
        default: Any | None = None,
    ) -> Any | None:
        record = self.storage.get(storage_key)
        data = record.data if record else {}
        return copy(data.get(dict_key, default))


class DisabledEventIsolation(BaseEventIsolation):
    @asynccontextmanager
    async def lock(self, key: StorageKey) -> AsyncGenerator[None, None]:
        yield

    async def close(self) -> None:
        pass


class _LockEntry:
    __slots__ = ("lock", "users")

    def __init__(self) -> None:
        self.lock = Lock()
        # Holders plus waiters: the entry is dropped when this reaches zero.
        self.users = 0


class _SimpleIsolationLock:
    """``async with`` context of :meth:`SimpleEventIsolation.lock`."""

    __slots__ = ("_entry", "_key", "_locks")

    def __init__(self, locks: dict[Hashable, _LockEntry], key: Hashable) -> None:
        self._locks = locks
        self._key = key
        self._entry: _LockEntry | None = None

    async def __aenter__(self) -> None:
        if self._entry is not None:
            msg = "lock context already entered"
            raise RuntimeError(msg)
        entry = self._locks.get(self._key)
        if entry is None:
            entry = self._locks[self._key] = _LockEntry()
        entry.users += 1
        self._entry = entry
        try:
            await entry.lock.acquire()
        except BaseException:  # cancelled while queued: the waiter leaves the entry
            self._leave(entry)
            raise

    async def __aexit__(self, *args: object) -> None:
        entry = self._entry
        if entry is None:
            msg = "lock context was not entered"
            raise RuntimeError(msg)
        self._entry = None
        entry.lock.release()
        self._leave(entry)

    def _leave(self, entry: _LockEntry) -> None:
        entry.users -= 1
        # No await between the check and the delete; the identity check keeps an entry
        # created after close() from being dropped by a holder of the cleared one.
        if not entry.users and self._locks.get(self._key) is entry:
            del self._locks[self._key]


class SimpleEventIsolation(BaseEventIsolation):
    """
    In-process event isolation: one :class:`asyncio.Lock` per key, dropped once it has
    no holder and no waiter.

    Like :class:`asyncio.Lock`, it is bound to a single event loop and is not thread-safe.
    """

    def __init__(self) -> None:
        self._locks: dict[Hashable, _LockEntry] = {}

    # The base declares an ``@asynccontextmanager``; any async context manager works at runtime.
    def lock(self, key: StorageKey) -> AbstractAsyncContextManager[None]:  # type: ignore[override]
        return _SimpleIsolationLock(self._locks, key)

    async def close(self) -> None:
        self._locks.clear()

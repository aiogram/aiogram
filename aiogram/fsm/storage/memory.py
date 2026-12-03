import time
from asyncio import AbstractEventLoop, Future, get_running_loop
from collections import deque
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager, nullcontext
from copy import copy
from dataclasses import dataclass, field
from threading import Lock, Thread
from types import TracebackType
from typing import Any, overload

from aiogram.exceptions import DataNotDictLikeError
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import (
    UNCHANGED,
    BaseEventIsolation,
    BaseStorage,
    StateType,
    StorageKey,
    StorageRecord,
    StorageWrite,
)


@dataclass
class MemoryStorageRecord:
    data: dict[str, Any] = field(default_factory=dict)
    state: str | None = None


class MemoryStorage(BaseStorage):
    """
    Default FSM storage; uses a regular :class:`dict` to store data and
    does not persist it across restarts.

    It is thread-safe at the map level: one :class:`threading.Lock` guards every read and
    write of :attr:`storage`, and :meth:`update_data`, :meth:`get_records` and
    :meth:`apply_writes` each run in a single critical section. :meth:`apply_writes` checks
    the data of every write before it applies any, so invalid data raises with nothing applied.
    Reads never create records, and a record whose state is :code:`None` and whose data is
    empty is removed.

    Copies are shallow, as in 3.x: nested mutable values returned by :meth:`get_data` and
    :meth:`get_value` are shared with the stored record, so change them only through
    :meth:`set_data` or :meth:`update_data`. Direct access to :attr:`storage` (a plain
    :code:`dict[StorageKey, MemoryStorageRecord]`) bypasses the lock and is not thread-safe.

    .. warning::

        This storage is not recommended for production use, as all data is lost
        when the bot restarts
    """

    stores_objects = True

    def __init__(self) -> None:
        self.storage: dict[StorageKey, MemoryStorageRecord] = {}
        # ponytail: one global lock (PD-21); shard it if contention is ever measured
        self._lock = Lock()

    def __copy__(self) -> "MemoryStorage":
        # a shallow copy shares the records, so it must share the lock that guards them too
        clone = object.__new__(type(self))
        clone.__dict__.update(self.__dict__)
        return clone

    def __getstate__(self) -> dict[str, Any]:
        # copy.deepcopy() and pickle copy the records, so the copy gets a lock of its own
        state = self.__dict__.copy()
        del state["_lock"]
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        self.__dict__.update(state)
        self._lock = Lock()

    async def close(self) -> None:
        pass

    def _put(self, key: StorageKey, record: MemoryStorageRecord) -> None:
        """Store the record, or drop it when it holds nothing. Call with the lock held."""
        if record.state is None and not record.data:
            self.storage.pop(key, None)
        else:
            self.storage[key] = record

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        state = state.state if isinstance(state, State) else state
        with self._lock:
            record = self.storage.get(key) or MemoryStorageRecord()
            record.state = state
            self._put(key, record)

    async def get_state(self, key: StorageKey) -> str | None:
        with self._lock:
            record = self.storage.get(key)
            return None if record is None else record.state

    @staticmethod
    def _plain_data(data: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            msg = f"Data must be a dict or dict-like object, got {type(data).__name__}"
            raise DataNotDictLikeError(msg)
        return dict(data)  # a plain dict: no user override runs under the lock later

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        data = self._plain_data(data)
        with self._lock:
            record = self.storage.get(key) or MemoryStorageRecord()
            record.data = data
            self._put(key, record)

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        with self._lock:
            record = self.storage.get(key)
            return {} if record is None else record.data.copy()

    async def update_data(self, key: StorageKey, data: Mapping[str, Any]) -> dict[str, Any]:
        """
        Merge data into the stored data (like :meth:`dict.update`) atomically:
        the read, the merge and the copy happen in one critical section.

        :param key: storage key
        :param data: partial data
        :return: a copy of the merged data
        """
        if type(data) is not dict:  # a user Mapping runs its own code: iterate it outside the lock
            data = dict(data)
        with self._lock:
            record = self.storage.get(key) or MemoryStorageRecord()
            record.data = merged = {**record.data, **data}  # a new dict, as the 3.x get+set did
            self._put(key, record)
            return merged.copy()

    async def get_records(self, *keys: StorageKey) -> list[StorageRecord]:
        with self._lock:
            records = [self.storage.get(key) for key in keys]
            return [
                StorageRecord()
                if record is None
                else StorageRecord(state=record.state, data=record.data.copy())
                for record in records
            ]

    async def apply_writes(self, *writes: StorageWrite) -> None:
        # check and normalise every write before the lock: a bad one raises with nothing applied
        prepared = [
            (
                write.key,
                write.state.state if isinstance(write.state, State) else write.state,
                write.data if write.data is UNCHANGED else self._plain_data(write.data),
            )
            for write in writes
        ]
        if not prepared:
            return
        with self._lock:
            for key, state, data in prepared:
                record = self.storage.get(key) or MemoryStorageRecord()
                if state is not UNCHANGED:
                    record.state = state
                if data is not UNCHANGED:
                    record.data = data
                self._put(key, record)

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
        with self._lock:
            record = self.storage.get(storage_key)
            value = default if record is None else record.data.get(dict_key, default)
        # copy() may run a user __copy__, so it stays outside the lock
        return copy(value)


_NULL_LOCK: nullcontext[None] = nullcontext()


class DisabledEventIsolation(BaseEventIsolation):
    """No isolation: updates of one key may run concurrently (the 3.x default)."""

    def lock(self, key: StorageKey) -> AbstractAsyncContextManager[None]:
        return _NULL_LOCK

    async def close(self) -> None:
        pass


class _Entry:
    """A held key of :class:`SimpleEventIsolation`: in the table only while the key is held."""

    __slots__ = ("held_since", "holder", "waiters")

    def __init__(self, holder: "_IsolationHandle") -> None:
        self.holder: _IsolationHandle | None = holder
        self.held_since = time.monotonic()
        self.waiters: deque[_IsolationHandle] | None = None  # created on the first contention


def _wake(future: "Future[None]") -> None:
    # Cancelled meanwhile: the waiter already owns the lock and passes it on itself.
    if not future.done():
        future.set_result(None)


def _off_thread(release: Any, *args: Any) -> None:
    # A finalized coroutine releases here: its GC may run inside a critical section of this
    # thread, where taking the (non-reentrant) mutex would deadlock.
    Thread(target=release, args=args, daemon=True).start()


class _IsolationHandle:
    """
    One acquisition of a :class:`SimpleEventIsolation` key: the async context manager
    :meth:`SimpleEventIsolation.lock` returns, the handle it yields, and, while it waits
    for the key, the queued waiter.
    """

    __slots__ = ("_entry", "_future", "_isolation", "_key", "_loop")

    # Set only when the handle queues as a waiter.
    _loop: AbstractEventLoop
    _future: "Future[None]"

    def __init__(self, isolation: "SimpleEventIsolation", key: StorageKey) -> None:
        self._isolation = isolation
        self._key = key
        self._entry: _Entry | None = None

    async def __aenter__(self) -> "_IsolationHandle":
        if self._entry is not None:
            msg = "isolation lock already entered"
            raise RuntimeError(msg)
        isolation = self._isolation
        new = _Entry(self)
        with isolation._mutex:
            entry = self._entry = isolation._locks.setdefault(self._key, new)
            if entry is new:  # uncontended: held, no future, no timer
                return self
            # Queue behind the holder even if it is about to leave: strict FIFO, no barging.
            self._loop = loop = get_running_loop()
            future = self._future = loop.create_future()
            if entry.waiters is None:
                entry.waiters = deque()
            entry.waiters.append(self)
        try:
            await future
        except GeneratorExit:  # finalized (coroutine closed): leave the queue, or pass the key on
            self._entry = None
            _off_thread(isolation._abandon, entry, self)
            raise
        except BaseException:
            self._entry = None
            isolation._abandon(entry, self)
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        entry = self._entry
        self._entry = None
        if exc_type is GeneratorExit:  # finalized inside the lock (its loop was closed)
            _off_thread(self._isolation._release, entry, self)
        else:
            self._isolation._release(entry, self)  # type: ignore[arg-type]  # entered => entry set


class SimpleEventIsolation(BaseEventIsolation):
    """
    In-process event isolation, the dispatcher's default: updates of one FSM key run one
    after another.

    One instance can be shared by several threads, each running its own event loop.
    Waiters get the key in arrival order. A key's entry exists only while the key is held,
    so the table is empty whenever no update runs.

    :code:`lock(key)` returns an async context manager that yields a handle of the
    acquisition (:code:`async with isolation.lock(key) as handle:`). The handle is for
    aiogram itself; entering one handle twice raises :class:`RuntimeError`.

    Isolation and the atomicity it gives
    :meth:`~aiogram.fsm.storage.base.BaseStorage.update_data` hold within one process:
    deployments with several processes use the storage's isolation
    (:meth:`~aiogram.fsm.storage.redis.RedisStorage.create_isolation`).
    A waiter whose event loop is closed is skipped. A task left inside the lock when its
    loop is closed without cancelling it releases the key when its coroutine is finalized.
    A waiter granted the key just before its loop closed, or whose loop is stopped but not
    closed, keeps the key.
    """

    def __init__(self) -> None:
        self._locks: dict[StorageKey, _Entry] = {}
        # ponytail: one table lock (PD-21). It caps a free-threaded process at ~0.6 M
        # acquires/s from 4 threads up (F-02, 3.14t); shard the table once the key hash is
        # cached (a shard index costs another StorageKey hash per acquire today).
        self._mutex = Lock()

    def __copy__(self) -> "SimpleEventIsolation":
        # a shallow copy shares the table, so it must share the lock that guards it too
        clone = object.__new__(type(self))
        clone.__dict__.update(self.__dict__)
        return clone

    def __getstate__(self) -> dict[str, Any]:
        # copy.deepcopy() and pickle: the copy starts empty; holders of the original
        # do not hold in it
        state = self.__dict__.copy()
        del state["_locks"], state["_mutex"]
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        self.__dict__.update(state)
        self._locks = {}
        self._mutex = Lock()

    def lock(self, key: StorageKey) -> _IsolationHandle:
        return _IsolationHandle(self, key)

    def _abandon(self, entry: _Entry, handle: _IsolationHandle) -> None:
        """A waiter left (cancelled): out of the queue, or, if already granted, pass it on."""
        with self._mutex:
            if entry.holder is not handle:
                # still queued, unless a releaser already skipped it (its loop is closed)
                if handle in entry.waiters:  # type: ignore[operator]  # queued => waiters exist
                    entry.waiters.remove(handle)  # type: ignore[union-attr]
                return
        self._release(entry, handle)

    def _release(self, entry: _Entry, owner: _IsolationHandle) -> None:
        """
        Hand the key from ``owner`` to the first waiter, or drop the entry.

        The next holder is set under the mutex before it is woken: ownership moves at that
        moment, so a waiter cancelled after it releases the key itself. A releaser whose
        wake-up fails (the waiter's loop is closed) releases on the waiter's behalf, unless
        the waiter passed the key on meanwhile: only the current holder releases.
        """
        while True:
            with self._mutex:
                if entry.holder is not owner:
                    return
                if not entry.waiters:
                    entry.holder = None
                    del self._locks[owner._key]
                    return
                owner = entry.holder = entry.waiters.popleft()
                entry.held_since = time.monotonic()
            loop, future = owner._loop, owner._future
            try:
                same_loop = loop is get_running_loop()
            except RuntimeError:  # a finalized handle releases from a thread without a loop
                same_loop = False
            if same_loop:
                _wake(future)
                return
            try:
                loop.call_soon_threadsafe(_wake, future)
            except RuntimeError:  # the waiter's loop is closed: release on its behalf
                continue
            return

    async def close(self) -> None:
        # The table empties itself; clearing it under live holders would admit a second
        # holder of their keys.
        pass

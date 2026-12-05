import time
from asyncio import (
    AbstractEventLoop,
    Future,
    Task,
    TimerHandle,
    current_task,
    get_running_loop,
)
from collections import deque
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager, nullcontext, suppress
from copy import copy
from dataclasses import dataclass, field
from threading import Lock, Thread
from types import TracebackType
from typing import Any, ClassVar, overload
from weakref import ref

from aiogram import loggers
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

    # state.release_isolation() is a no-op here, not a NotImplementedError (see IsolationScope)
    _holds_nothing: ClassVar[bool] = True

    def lock(self, key: StorageKey) -> AbstractAsyncContextManager[None]:
        return _NULL_LOCK

    async def close(self) -> None:
        pass


class _Entry:
    """A held key of :class:`SimpleEventIsolation`: in the table only while the key is held."""

    __slots__ = ("armed", "hold", "held_since", "holder", "timer", "waiters", "warned")

    def __init__(self, holder: "_IsolationHandle") -> None:
        self.holder: _IsolationHandle | None = holder
        self.held_since = time.monotonic()
        self.waiters: deque[_IsolationHandle] | None = None  # created on the first contention
        # The hold-time warning, set on the first contention (``_contend``), so the
        # uncontended path does not pay for them: ``hold`` counts the holds of this entry, so a
        # timer armed for one hold never reports the next; ``armed`` / ``warned``: a timer
        # exists / a warning was logged for the current hold; ``timer``: the pending timer of
        # the current hold and its loop, cancelled when the hold ends.
        self.hold: int
        self.armed: bool
        self.warned: bool
        self.timer: tuple[AbstractEventLoop, TimerHandle] | None

    def contend(self) -> "deque[_IsolationHandle]":
        """The waiter queue, created with the warning fields on the first contention."""
        if self.waiters is None:
            self.waiters = deque()
            self.hold = 0
            self.armed = self.warned = False
            self.timer = None
        return self.waiters


def _wake(future: "Future[None]") -> None:
    # Cancelled meanwhile: the waiter already owns the lock and passes it on itself.
    if not future.done():
        future.set_result(None)


def _cancel(loop: AbstractEventLoop, handle: TimerHandle) -> None:
    # TimerHandle.cancel() is not thread-safe: cancel on the timer's own loop
    try:
        same_loop = loop is get_running_loop()
    except RuntimeError:
        same_loop = False
    if same_loop:
        handle.cancel()
        return
    with suppress(RuntimeError):  # its loop is closed: the timer never fires
        loop.call_soon_threadsafe(handle.cancel)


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

    __slots__ = ("_entry", "_future", "_isolation", "_key", "_loop", "_task")

    # Set only when the handle queues as a waiter.
    _loop: AbstractEventLoop
    _future: "Future[None]"

    def __init__(self, isolation: "SimpleEventIsolation", key: StorageKey) -> None:
        self._isolation = isolation
        self._key = key
        self._entry: _Entry | None = None
        # A weak reference: the task holds this handle through its coroutine, and a strong
        # back reference would keep a finalized holder from releasing on garbage collection.
        self._task: ref[Task[Any]] | None = None

    @property
    def held(self) -> bool:
        entry = self._entry
        return entry is not None and entry.holder is self

    async def __aenter__(self) -> "_IsolationHandle":
        if self._entry is not None:
            msg = "isolation lock already entered"
            raise RuntimeError(msg)
        isolation = self._isolation
        task = current_task()
        self._task = None if task is None else ref(task)
        new = _Entry(self)
        with isolation._mutex:
            entry = isolation._locks.setdefault(self._key, new)
            if entry is new:  # uncontended: held, no future, no timer
                self._entry = entry
                return self
            held_by = entry.holder._task  # type: ignore[union-attr]  # in the table => held
            if task is not None and held_by is not None and held_by() is task:
                self._task = None
                msg = (
                    f"the isolation lock of {self._key} is already held by this task: a nested "
                    "update of the same FSM key would wait for itself forever. Wrap the wait "
                    "in `async with state.release_isolation():`"
                )
                raise RuntimeError(msg)
            # Queue behind the holder even if it is about to leave: strict FIFO, no barging.
            self._entry = entry
            self._loop = loop = get_running_loop()
            future = self._future = loop.create_future()
            entry.contend().append(self)
            timer, hold = isolation._arm(entry), entry.hold
        if timer is not None:
            isolation._schedule(loop, timer, entry, hold)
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
        if entry.waiters and isolation.warn_after is not None:  # granted with others queued
            with isolation._mutex:
                timer = isolation._arm(entry) if entry.holder is self else None
                hold = entry.hold
            if timer is not None:
                isolation._schedule(loop, timer, entry, hold)
        return self

    async def _release(self) -> None:
        """Let the next waiter have the key (:meth:`IsolationScope.release_isolation`)."""
        entry = self._entry
        self._entry = None
        self._isolation._release(entry, self)  # type: ignore[arg-type]  # held => entry set

    # Queue for the key again, behind the waiters that came meanwhile (an alias: no extra frame)
    _reacquire = __aenter__

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        entry = self._entry
        if entry is None:  # cancelled while re-acquiring after release_isolation(): holds nothing
            return
        self._entry = None
        if exc_type is GeneratorExit:  # finalized inside the lock (its loop was closed)
            _off_thread(self._isolation._release, entry, self)
        else:
            self._isolation._release(entry, self)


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

    Acquiring a key that the current task already holds raises :class:`RuntimeError` instead
    of waiting forever (a nested :code:`feed_update` of the same FSM key); other tasks, child
    tasks included, wait as usual.

    :param warn_after: log one WARNING on the :code:`aiogram.fsm` logger when a key is held
        longer than this many seconds (:code:`extra`: :code:`fsm_key`, :code:`held_seconds`).
        A key someone waits for is reported as soon as the time is up, any other key when it
        is released. :code:`None` disables the warning.
    """

    def __init__(self, warn_after: float | None = 30.0) -> None:
        self.warn_after = warn_after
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

    def _arm(self, entry: _Entry) -> float | None:
        """
        Claim the hold-time timer of the entry's current hold. Call with the mutex held; the
        caller schedules :meth:`_overdue` after the returned delay, if one is returned.
        """
        if self.warn_after is None or entry.armed:
            return None
        entry.armed = True
        return max(0.0, self.warn_after - (time.monotonic() - entry.held_since))

    def _schedule(self, loop: AbstractEventLoop, delay: float, entry: _Entry, hold: int) -> None:
        """Start the timer of ``hold`` on ``loop`` (the running one) and attach it to the entry."""
        handle = loop.call_later(delay, self._overdue, entry, hold)
        with self._mutex:
            current = entry.holder is not None and entry.hold == hold
            if current:
                entry.timer = (loop, handle)
        if not current:  # the hold ended meanwhile
            handle.cancel()

    def _overdue(self, entry: _Entry, hold: int) -> None:
        """The hold-time timer: warn if the hold it was armed for still lasts."""
        with self._mutex:
            holder = entry.holder
            if holder is None or entry.hold != hold or entry.warned:
                return
            entry.warned = True
            held = time.monotonic() - entry.held_since
        self._warn(holder._key, held)

    def _warn(self, key: StorageKey, held: float) -> None:
        loggers.fsm.warning(
            "The isolation lock of %s has been held for %.1f s (warn_after=%s). A handler that "
            "waits for a later update of the same FSM key must wrap the wait in "
            "`async with state.release_isolation():`",
            key,
            held,
            self.warn_after,
            extra={"fsm_key": key, "held_seconds": held},
        )

    def _release(self, entry: _Entry, owner: _IsolationHandle) -> None:
        """
        Hand the key from ``owner`` to the first waiter, or drop the entry.

        The next holder is set under the mutex before it is woken: ownership moves at that
        moment, so a waiter cancelled after it releases the key itself. A releaser whose
        wake-up fails (the waiter's loop is closed) releases on the waiter's behalf, unless
        the waiter passed the key on meanwhile: only the current holder releases.
        """
        key, warn_after = owner._key, self.warn_after
        timer = None
        with self._mutex:  # the fast path: nobody waits
            since = None
            if entry.holder is owner and not entry.waiters:
                entry.holder = None
                del self._locks[key]
                since = entry.held_since
                if entry.waiters is not None:  # was contended: the timer fields exist
                    timer, entry.timer = entry.timer, None
        if timer is not None:
            _cancel(*timer)
        if since is not None:
            if warn_after is not None:
                held = time.monotonic() - since
                # ``warned`` exists only if the key was contended; a dropped entry is final
                if held > warn_after and not getattr(entry, "warned", False):
                    self._warn(key, held)
            return
        overdue: float | None = None
        while True:
            now = time.monotonic()
            with self._mutex:
                if entry.holder is not owner:
                    break
                if (
                    warn_after is not None
                    and not entry.warned
                    and now - entry.held_since > warn_after
                ):
                    entry.warned = True
                    overdue = now - entry.held_since
                if entry.timer is not None:
                    timer, entry.timer = entry.timer, None
                if not entry.waiters:
                    entry.holder = None
                    del self._locks[key]
                    break
                owner = entry.holder = entry.waiters.popleft()
                entry.held_since = now
                entry.hold += 1
                entry.armed = entry.warned = False
            loop, future = owner._loop, owner._future
            try:
                same_loop = loop is get_running_loop()
            except RuntimeError:  # a finalized handle releases from a thread without a loop
                same_loop = False
            if same_loop:
                _wake(future)
                break
            try:
                loop.call_soon_threadsafe(_wake, future)
            except RuntimeError:  # the waiter's loop is closed: release on its behalf
                continue
            break
        if timer is not None:
            _cancel(*timer)
        if overdue is not None:
            self._warn(key, overdue)

    async def close(self) -> None:
        # The table empties itself; clearing it under live holders would admit a second
        # holder of their keys.
        pass

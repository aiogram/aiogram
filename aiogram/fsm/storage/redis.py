import asyncio
import json
import time
import weakref
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, cast

from redis.asyncio.client import Redis
from redis.asyncio.cluster import RedisCluster
from redis.asyncio.connection import ConnectionPool
from redis.asyncio.lock import Lock
from redis.exceptions import LockError
from redis.typing import ExpiryT

from aiogram import loggers
from aiogram.exceptions import DataNotDictLikeError
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import (
    UNCHANGED,
    BaseEventIsolation,
    BaseStorage,
    DefaultKeyBuilder,
    KeyBuilder,
    StateType,
    StorageKey,
    StorageRecord,
    StorageWrite,
)

DEFAULT_REDIS_LOCK_KWARGS = {"timeout": 60}
_JsonLoads = Callable[..., Any]
_JsonDumps = Callable[..., str]


# PD-09: a redis-py client is loop-bound, so the binding is kept per client: a storage and the
# isolation it creates share one client, hence one loop. Cleared when the storage closes it.
_CLIENT_LOOPS: "weakref.WeakKeyDictionary[Redis | RedisCluster, asyncio.AbstractEventLoop]" = (
    weakref.WeakKeyDictionary()
)


class _LoopBound:
    redis: Redis | RedisCluster

    def _check_loop(self) -> None:
        """Bind the client to the first running loop that uses it; raise from any other loop."""
        loop = asyncio.get_running_loop()
        # ponytail: two loops racing on the very first call can both pass; the next call raises
        if _CLIENT_LOOPS.setdefault(self.redis, loop) is not loop:
            msg = (
                f"{type(self).__name__} is used from a second event loop: one storage per event "
                "loop; multi-Runner/sharded deployments with Redis are unsupported in 4.0"
            )
            raise RuntimeError(msg)


class RedisStorage(_LoopBound, BaseStorage):
    """
    Redis storage requires the :code:`redis` package (:code:`pip install redis`)

    The keys and values are those of aiogram 3.x: :code:`<key>:state` holds the state string and
    :code:`<key>:data` the :code:`json_dumps` text of the data, so 3.x and 4.0 read each other's
    records. :meth:`get_records` and :meth:`apply_writes` send one non-transactional pipeline (one
    round trip; with :code:`RedisCluster`, one per node), with no Lua scripts.

    :meth:`update_data` reads, merges and writes the data, so it is atomic only while event
    isolation holds the key: :code:`SimpleEventIsolation` serialises one process, and
    deployments with several processes need :meth:`create_isolation`.

    The storage is single-loop: the first running event loop that uses its client owns it (the
    isolation from :meth:`create_isolation` shares the binding), and a call from another loop
    raises :class:`RuntimeError`. :meth:`close` is not checked and releases the binding, so a
    closed storage can be used again from a new loop.

    A subclass that overrides :meth:`get_state` / :meth:`get_data` (or the setters) gets the
    base :meth:`get_records` (or :meth:`apply_writes`), which calls its overrides.
    """

    def __init__(
        self,
        redis: Redis | RedisCluster,
        key_builder: KeyBuilder | None = None,
        state_ttl: ExpiryT | None = None,
        data_ttl: ExpiryT | None = None,
        json_loads: _JsonLoads = json.loads,
        json_dumps: _JsonDumps = json.dumps,
    ) -> None:
        """
        :param redis: instance of Redis connection (:code:`Redis` or :code:`RedisCluster`)
        :param key_builder: builder that helps to convert contextual key to string
        :param state_ttl: TTL for state records
        :param data_ttl: TTL for data records
        """
        if key_builder is None:
            key_builder = DefaultKeyBuilder()
        self.redis = redis
        self.key_builder = key_builder
        self.state_ttl = state_ttl
        self.data_ttl = data_ttl
        self.json_loads = json_loads
        self.json_dumps = json_dumps

    @classmethod
    def from_url(
        cls,
        url: str,
        connection_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> "RedisStorage":
        """
        Create an instance of :class:`RedisStorage` with the specified connection url

        :param url: the connection url (i.e. :code:`redis://user:password@host:port/db`)
        :param connection_kwargs: see :code:`redis` docs
        :param kwargs: arguments passed to :class:`RedisStorage`
        :return: an instance of :class:`RedisStorage`
        """
        if connection_kwargs is None:
            connection_kwargs = {}
        pool = ConnectionPool.from_url(url, **connection_kwargs)
        redis = Redis(connection_pool=pool)
        return cls(redis=redis, **kwargs)

    def create_isolation(self, **kwargs: Any) -> "RedisEventIsolation":
        return RedisEventIsolation(redis=self.redis, key_builder=self.key_builder, **kwargs)

    async def close(self) -> None:
        _CLIENT_LOOPS.pop(self.redis, None)
        if isinstance(self.redis, RedisCluster):
            await self.redis.aclose()
        else:
            # the lowest-deps CI job does not narrow the union here; newer environments do
            await self.redis.aclose(close_connection_pool=True)  # type: ignore[call-arg,unused-ignore]

    async def set_state(
        self,
        key: StorageKey,
        state: StateType = None,
    ) -> None:
        self._check_loop()
        redis_key = self.key_builder.build(key, "state")
        if state is None:
            await self.redis.delete(redis_key)
        else:
            await self.redis.set(
                redis_key,
                cast(str, state.state if isinstance(state, State) else state),
                ex=self.state_ttl,
            )

    async def get_state(
        self,
        key: StorageKey,
    ) -> str | None:
        self._check_loop()
        redis_key = self.key_builder.build(key, "state")
        return self._decode_state(await self.redis.get(redis_key))

    @staticmethod
    def _decode_state(value: Any) -> str | None:
        if isinstance(value, bytes):
            return value.decode("utf-8")
        return cast(str | None, value)

    async def set_data(
        self,
        key: StorageKey,
        data: Mapping[str, Any],
    ) -> None:
        self._check_loop()
        if not isinstance(data, dict):
            msg = f"Data must be a dict or dict-like object, got {type(data).__name__}"
            raise DataNotDictLikeError(msg)

        redis_key = self.key_builder.build(key, "data")
        if not data:
            await self.redis.delete(redis_key)
            return
        await self.redis.set(
            redis_key,
            self.json_dumps(data),
            ex=self.data_ttl,
        )

    async def get_data(
        self,
        key: StorageKey,
    ) -> dict[str, Any]:
        self._check_loop()
        redis_key = self.key_builder.build(key, "data")
        return self._decode_data(await self.redis.get(redis_key))

    def _decode_data(self, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        return cast(dict[str, Any], self.json_loads(value))

    async def get_records(self, *keys: StorageKey) -> list[StorageRecord]:
        """
        Read state and data of the keys with one pipeline of :code:`GET` pairs (one round trip).

        :param keys: storage keys, duplicates allowed
        :return: one record per key, in the order of the keys
        """
        self._check_loop()
        if not keys:
            return []
        cls = type(self)
        if (
            cls.get_state is not RedisStorage.get_state
            or cls.get_data is not RedisStorage.get_data
        ):
            return await super().get_records(*keys)
        async with self.redis.pipeline(transaction=False) as pipe:
            for key in keys:
                pipe.get(self.key_builder.build(key, "state"))
                pipe.get(self.key_builder.build(key, "data"))
            values = await pipe.execute()
        return [
            StorageRecord(state=self._decode_state(state), data=dict(self._decode_data(data)))
            for state, data in zip(values[::2], values[1::2], strict=True)
        ]

    async def apply_writes(self, *writes: StorageWrite) -> None:
        """
        Apply the writes with one pipeline of :code:`SET`/:code:`DEL` (one round trip), in order.

        Every write is checked and its data dumped before anything is sent, so invalid data
        raises with nothing applied. The pipeline is not a transaction.

        :param writes: writes to apply
        """
        self._check_loop()
        cls = type(self)
        if (
            cls.set_state is not RedisStorage.set_state
            or cls.set_data is not RedisStorage.set_data
        ):
            await super().apply_writes(*writes)
            return
        commands: list[tuple[str, str | None, ExpiryT | None]] = []
        for write in writes:
            if write.state is not UNCHANGED:
                state = write.state.state if isinstance(write.state, State) else write.state
                commands.append(
                    (self.key_builder.build(write.key, "state"), state, self.state_ttl)
                )
            if write.data is not UNCHANGED:
                if not isinstance(write.data, dict):
                    msg = (
                        f"Data must be a dict or dict-like object, got {type(write.data).__name__}"
                    )
                    raise DataNotDictLikeError(msg)
                data = self.json_dumps(write.data) if write.data else None
                commands.append((self.key_builder.build(write.key, "data"), data, self.data_ttl))
        if not commands:
            return
        async with self.redis.pipeline(transaction=False) as pipe:
            for redis_key, value, ttl in commands:
                if value is None:
                    pipe.delete(redis_key)
                else:
                    pipe.set(redis_key, value, ex=ttl)
            await pipe.execute()

    @property
    def _raw_reads(self) -> bool:
        """Typed reads may take the stored bytes (:meth:`_get_data_raw`): ``json_loads`` is the
        stdlib default, so parsing the bytes in one pass gives what it would (PD-36), and
        :meth:`get_data` is not overridden."""
        return self.json_loads is json.loads and type(self).get_data is RedisStorage.get_data

    @property
    def _raw_writes(self) -> bool:
        """Typed writes may store bytes dumped by the converter core (:meth:`_set_data_raw`):
        ``json_dumps`` is the stdlib default (PD-36) and :meth:`set_data` is not overridden."""
        return self.json_dumps is json.dumps and type(self).set_data is RedisStorage.set_data

    async def _get_data_raw(self, key: StorageKey) -> bytes | str | None:
        """Internal hook (PD-36): the stored data as JSON text, ``None`` when there is none.

        Only for typed reads when :attr:`_raw_reads` is true; otherwise they go through
        :meth:`get_data` and ``json_loads``.
        """
        self._check_loop()
        value = await self.redis.get(self.key_builder.build(key, "data"))
        return cast(bytes | str | None, value)

    async def _set_data_raw(self, key: StorageKey, data: bytes) -> None:
        """Internal hook (PD-36): store JSON bytes (``JsonSchema.dump_json``) as :meth:`set_data`
        stores ``json_dumps(data)``; an empty object deletes the key, as an empty dict does.

        Only for typed writes when :attr:`_raw_writes` is true.
        """
        self._check_loop()
        redis_key = self.key_builder.build(key, "data")
        if data == b"{}":
            await self.redis.delete(redis_key)
            return
        await self.redis.set(redis_key, data, ex=self.data_ttl)


class RedisEventIsolation(_LoopBound, BaseEventIsolation):
    """
    Event isolation through redis-py locks, for deployments with several processes.

    Single-loop like :class:`RedisStorage`: a :meth:`lock` from a second running event loop
    raises :class:`RuntimeError`.

    Acquiring a key that the current task already holds through this isolation raises
    :class:`RuntimeError` instead of waiting until the lock expires. The redis-py lock is
    not fair: after :meth:`~aiogram.fsm.context.FSMContext.release_isolation` the handler
    takes the key back when redis-py next succeeds, not in arrival order.

    :param warn_after: log one WARNING on the :code:`aiogram.fsm` logger when a key is held
        longer than this many seconds; :code:`None` disables it. The lock itself expires
        after :code:`lock_kwargs["timeout"]` seconds (60 by default), whoever holds it.
    """

    def __init__(
        self,
        redis: Redis | RedisCluster,
        key_builder: KeyBuilder | None = None,
        lock_kwargs: dict[str, Any] | None = None,
        warn_after: float | None = 30.0,
    ) -> None:
        if key_builder is None:
            key_builder = DefaultKeyBuilder()
        if lock_kwargs is None:
            lock_kwargs = DEFAULT_REDIS_LOCK_KWARGS
        self.redis = redis
        self.key_builder = key_builder
        self.lock_kwargs = lock_kwargs
        self.warn_after = warn_after
        # PD-26: the in-process holder task of each held key
        self._holders: dict[StorageKey, weakref.ref[asyncio.Task[Any]]] = {}

    @classmethod
    def from_url(
        cls,
        url: str,
        connection_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> "RedisEventIsolation":
        if connection_kwargs is None:
            connection_kwargs = {}
        pool = ConnectionPool.from_url(url, **connection_kwargs)
        redis = Redis(connection_pool=pool)
        return cls(redis=redis, **kwargs)

    def lock(self, key: StorageKey) -> "_RedisIsolationHandle":
        return _RedisIsolationHandle(self, key)

    async def close(self) -> None:
        pass


class _RedisIsolationHandle:
    """One acquisition of a :class:`RedisEventIsolation` key, and the handle it yields."""

    def __init__(self, isolation: RedisEventIsolation, key: StorageKey) -> None:
        self._isolation = isolation
        self._key = key
        self._lock: Lock | None = None
        self._task: weakref.ref[asyncio.Task[Any]] | None = None
        self._since = 0.0
        self._timer: asyncio.TimerHandle | None = None
        self.held = False

    async def __aenter__(self) -> "_RedisIsolationHandle":
        isolation = self._isolation
        isolation._check_loop()
        task = asyncio.current_task()
        held_by = isolation._holders.get(self._key)
        if task is not None and held_by is not None and held_by() is task:
            msg = (
                f"the isolation lock of {self._key} is already held by this task: a nested "
                "update of the same FSM key would wait for itself until the lock expires. Wrap "
                "the wait in `async with state.release_isolation():`"
            )
            raise RuntimeError(msg)
        if self._lock is None:
            name = isolation.key_builder.build(self._key, "lock")
            self._lock = isolation.redis.lock(name=name, **isolation.lock_kwargs, lock_class=Lock)
        if not await self._lock.acquire():
            msg = "Unable to acquire lock within the time specified"
            raise LockError(msg)  # type: ignore[no-untyped-call,unused-ignore]
        self.held = True
        if task is not None:
            # weak: the task holds this handle through its coroutine
            self._task = isolation._holders[self._key] = weakref.ref(task)
        self._since = time.monotonic()
        if isolation.warn_after is not None:
            self._timer = asyncio.get_running_loop().call_later(
                isolation.warn_after, self._overdue
            )
        return self

    def _overdue(self) -> None:
        self._timer = None
        held = time.monotonic() - self._since
        loggers.fsm.warning(
            "The isolation lock of %s has been held for %.1f s (warn_after=%s). A handler that "
            "waits for a later update of the same FSM key must wrap the wait in "
            "`async with state.release_isolation():`",
            self._key,
            held,
            self._isolation.warn_after,
            extra={"fsm_key": self._key, "held_seconds": held},
        )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self.held:
            await self._release()

    async def _release(self) -> None:
        self.held = False
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        holders = self._isolation._holders
        # the lock may have expired and been taken by another task of this process meanwhile
        if self._task is not None and holders.get(self._key) is self._task:
            del holders[self._key]
        self._task = None
        lock = cast(Lock, self._lock)  # held => created
        try:
            await lock.release()
        except LockError:  # expired meanwhile: honour lock_kwargs as redis-py's __aexit__ does
            if getattr(lock, "raise_on_release_error", True):
                raise
            loggers.fsm.warning(
                "The isolation lock of %s expired before it was released", self._key
            )

    _reacquire = __aenter__  # takes the key again when redis-py next succeeds

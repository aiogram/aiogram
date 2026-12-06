########
Storages
########

Storages out of the box
=======================

MemoryStorage
-------------

.. autoclass:: aiogram.fsm.storage.memory.MemoryStorage
    :members: __init__
    :member-order: bysource

Event isolation in one process
------------------------------

.. autoclass:: aiogram.fsm.storage.memory.SimpleEventIsolation

.. autoclass:: aiogram.fsm.storage.memory.DisabledEventIsolation

.. autoclass:: aiogram.fsm.storage.base.IsolationScope
    :members: add_release_hook, release_isolation, run_release_hooks
    :member-order: bysource

RedisStorage
------------

.. autoclass:: aiogram.fsm.storage.redis.RedisStorage
    :members: __init__, from_url
    :member-order: bysource

The key layout and the stored values are those of aiogram 3.x, so a bot can move between 3.x
and 4.0 on the same Redis database without a migration.

**One event loop.** A Redis client is bound to the event loop it runs in, so
:class:`RedisStorage` and :class:`RedisEventIsolation` are single-loop: the first loop that uses
one owns it, and a call from another running loop raises :class:`RuntimeError`. Create one
storage per event loop; multi-Runner and sharded deployments with Redis are not supported in 4.0.

**Several processes.** :code:`update_data` reads, merges and writes the data, and is atomic
only while event isolation holds the key. :class:`~aiogram.fsm.storage.memory.SimpleEventIsolation`
serialises the updates of one process; when several processes (or hosts) serve one bot, use the
Redis lock isolation:

.. code-block:: python

    storage = RedisStorage.from_url("redis://localhost:6379/0")
    dp = Dispatcher(storage=storage, events_isolation=storage.create_isolation())

The lock of :class:`RedisEventIsolation` is a redis-py lock with :code:`timeout=60` by default
(:code:`DEFAULT_REDIS_LOCK_KWARGS`): a handler that holds the lock for longer than 60 seconds
loses it, and the next update of the same key can run alongside. Pass
:code:`lock_kwargs` to :meth:`RedisStorage.create_isolation` to change it.
Both isolations log a WARNING on the :code:`aiogram.fsm` logger when a key is held longer than
:code:`warn_after` seconds (30 by default; :code:`storage.create_isolation(warn_after=None)`
disables it). After :code:`state.release_isolation()` the Redis lock is taken back when redis-py
next succeeds, not in arrival order.

**Scenes** keep their history under a separate destiny, so a storage used with scenes needs
:code:`DefaultKeyBuilder(with_destiny=True)`.

**Redis Cluster.** Pass a :code:`redis.asyncio.cluster.RedisCluster` client as :code:`redis`.
The storage runs no Lua scripts and no multi-key commands, and its pipelines are not
transactions, so keys may live in different slots; a pipeline then takes one round trip per
node.

.. autoclass:: aiogram.fsm.storage.redis.RedisEventIsolation
    :members: __init__, from_url
    :member-order: bysource

PyMongoStorage
--------------

.. autoclass:: aiogram.fsm.storage.pymongo.PyMongoStorage
    :members: __init__, from_url
    :member-order: bysource

KeyBuilder
------------

Keys inside Redis and Mongo storages can be customized via key builders:

.. autoclass:: aiogram.fsm.storage.base.KeyBuilder
    :members:
    :member-order: bysource

.. autoclass:: aiogram.fsm.storage.base.DefaultKeyBuilder
    :members:
    :member-order: bysource


Writing own storages
====================

.. autoclass:: aiogram.fsm.storage.base.BaseStorage
    :members:
    :member-order: bysource

Records and batches
-------------------

:meth:`BaseStorage.get_records <aiogram.fsm.storage.base.BaseStorage.get_records>` and
:meth:`BaseStorage.apply_writes <aiogram.fsm.storage.base.BaseStorage.apply_writes>` read and write
several keys at once. A storage that implements only the abstract methods gets working fallbacks;
override them to read or write in one round trip.

.. autoclass:: aiogram.fsm.storage.base.StorageRecord
    :members:

.. autoclass:: aiogram.fsm.storage.base.StorageWrite
    :members:

.. autodata:: aiogram.fsm.storage.base.UNCHANGED
    :no-value:

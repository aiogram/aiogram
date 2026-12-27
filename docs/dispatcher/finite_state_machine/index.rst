.. _Finite State Machine:

====================
Finite State Machine
====================

    A finite-state machine (FSM) or finite-state automaton (FSA, plural: automata), finite automaton,
    or simply a state machine, is a mathematical model of computation.

    It is an abstract machine that can be in exactly one of a finite number of states at any given time.
    The FSM can change from one state to another in response to some inputs;
    the change from one state to another is called a transition.

    An FSM is defined by a list of its states, its initial state,
    and the inputs that trigger each transition.

    .. raw:: html

        <hr>

    Source: `WikiPedia <wiki>`_

Usage example
=============

Not all functionality of the bot can be implemented as single handler,
for example you will need to collect some data from user in separated steps you will need to use FSM.


.. image:: ../../_static/fsm_example.png
    :alt: FSM Example

Let's see how to do that step-by-step

Step by step
------------

Before handle any states you will need to specify what kind of states you want to handle

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: Form

And then write handler for each state separately from the start of dialog

Here is dialog can be started only via command :code:`/start`, so lets handle it and make transition user to state :code:`Form.name`

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: command_start

After that you will need to save some data to the storage and make transition to next step.

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: process_name

At the next steps user can make different answers, it can be `yes`, `no` or any other

Handle :code:`yes` and soon we need to handle :code:`Form.language` state

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: process_like_write_bots

Handle :code:`no`

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: process_dont_like_write_bots

And handle any other answers

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: process_unknown_write_bots

All possible cases of `like_bots` step was covered, let's implement finally step

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: process_language

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: show_summary

And now you have covered all steps from the image, but you can make possibility to cancel conversation, lets do that via command or text

.. literalinclude:: ../../../examples/finite_state_machine.py
    :pyobject: cancel_handler

Complete example
----------------
.. literalinclude:: ../../../examples/finite_state_machine.py
    :language: python
    :linenos:


Changing state for another user
-------------------------------

In some cases, you might need to change the state for a user other than the one who triggered the current handler.
For example, you might want to change the state of a user based on an admin's command.

To do this, you can use the ``get_context`` method of the FSM middleware through the dispatcher:

.. code-block:: python

    @example_router.message(Command("example"))
    async def command_example(message: Message, dispatcher: Dispatcher, bot: Bot):
        user_id = ...  # Get the user ID in the way that you need
        state = dispatcher.fsm.get_context(
            bot=bot,
            chat_id=user_id,
            user_id=user_id,
        )

        # Now you can use the state context to change the state for the specified user
        await state.set_state(YourState.some_state)

        # Or store data in the state
        await state.update_data(some_key="some_value")

        # Or clear the state
        await state.clear()

This allows you to manage the state of any user in your bot, not just the one who triggered the current handler.


Event isolation
---------------

Updates that share an FSM key (by default one user in one chat, see :doc:`strategy`)
run one after another: the dispatcher holds the key's lock while the update's handlers run and reads the
state only after it has the lock. This is on by default in 4.0
(:class:`~aiogram.fsm.storage.memory.SimpleEventIsolation`), so two quick messages from one user no
longer race on :code:`state.update_data(...)`. Updates of different keys still run concurrently.

- The lock is in-process. It works across the threads and event loops of one process; with several
  processes (or hosts) serving one bot, use the storage's isolation, for example
  :code:`events_isolation=storage.create_isolation()` with
  :class:`~aiogram.fsm.storage.redis.RedisStorage`. A dispatcher built with
  such a storage and no :code:`events_isolation` logs a warning on the :code:`aiogram.fsm` logger.
- A handler that waits for a *later* update of its own key ("ask and wait" helpers, a nested
  :code:`feed_update` of the same user and chat) must release the lock while it waits, or that
  update queues behind it forever. A nested :code:`feed_update` of the same key in the same task
  raises :class:`RuntimeError` instead of waiting.
- A key held longer than 30 seconds logs a WARNING on the :code:`aiogram.fsm` logger, with
  :code:`fsm_key` and :code:`held_seconds` in the record
  (:code:`SimpleEventIsolation(warn_after=...)`, :code:`None` disables it).
- :code:`Dispatcher(events_isolation=DisabledEventIsolation())` restores the 3.x behaviour, where updates
  of one key may run concurrently.

Wrap such a wait in :meth:`~aiogram.fsm.context.FSMContext.release_isolation`: other updates of
the key run meanwhile, and the handler takes the lock back after the block, behind the updates
that queued. The state may have changed by then, so read it again instead of trusting
:code:`raw_state`:

.. code-block:: python

    @router.message(Form.confirm)
    async def confirm(message: Message, state: FSMContext) -> None:
        await message.answer("Send the code")
        async with state.release_isolation():
            code = await wait_for_reply(message.chat.id)
        if await state.get_state() != Form.confirm.state:
            return  # another update moved the user on meanwhile
        ...

.. code-block:: python

    from aiogram.fsm.storage.memory import DisabledEventIsolation

    dp = Dispatcher(events_isolation=DisabledEventIsolation())

Integrations that must finish their work before the next update of the key starts (closing a
session opened for the update) register a hook on the update's
:class:`~aiogram.fsm.storage.base.IsolationScope`, available as :code:`isolation_scope`:

.. code-block:: python

    async def middleware(ctx: MiddlewareContext) -> Any:
        session = await open_session()
        ctx.data["isolation_scope"].add_release_hook(session.close)
        return await ctx.next()

Hooks run last in, first out, when the update's handlers are done and before the lock is
released; every update gets a scope, with or without an FSM key (a dispatcher created with
:code:`disable_fsm=True` has none).


Typed data
==========

The data of a state is a :code:`dict`, and the dict API stays as it is. You can also declare the
data as a class and let :class:`~aiogram.fsm.context.FSMContext` convert it at its boundary:

.. code-block:: python

    from datetime import datetime

    from aiogram.fsm.data import FSMData

    class Address(FSMData):
        city: str
        zip: str | None = None

    class OrderForm(FSMData):
        item_id: int
        qty: int = 1
        address: Address | None = None  # nested
        tags: list[str] = []            # copied per instance
        created: datetime | None = None

    form = await state.get_data(OrderForm)          # -> OrderForm (checked)
    await state.update_data(OrderForm, qty=2)       # typed patch: each field is checked
    await state.update_data(OrderForm(item_id=5))   # merges only the fields given explicitly
    await state.set_data(form.replace(qty=2))       # writes the full model
    await state.get_data()                          # dict API unchanged

:class:`~aiogram.fsm.data.FSMData` is a frozen class with a keyword-only constructor that checks
every value. Fields, defaults, :code:`field(...)`, stored keys (:code:`Key`) and converters are
those of :mod:`aiogram.utils.converters`; :code:`replace(**changes)` returns a checked copy.

- :code:`get_data(Form)` loads the stored data; keys the class does not declare are ignored.
- :code:`update_data(Form, **fields)` checks each field without a full model and merges it into the
  stored data (other keys are kept), then returns the merged data loaded into :code:`Form`. The
  field names are checked at runtime only: a type checker sees :code:`**kwargs`. A field named
  :code:`data` cannot be passed this way (it is the method's own parameter); pass an instance.
- :code:`update_data(form)` merges only the fields given to the constructor, so a default
  (:code:`qty=1`) never overwrites a stored :code:`qty`.
- :code:`set_data(form)` replaces the whole data with the model, as :code:`set_data(dict)` does.

A field may be a union of models, :code:`place: Place | Venue`. The stored object does not name its
class, so :code:`get_data` picks one by its keys: the first member, left to right, that loads and
declares every stored key, also in nested models. If there is none (a key left from a removed
field), it is the first member that loads, and the keys it does not declare are ignored. A member
that has all fields of another one plus some with defaults takes the data of both when it comes
first: put it last, or store a tag, which leaves nothing to guess:

.. code-block:: python

    from typing import Annotated, Literal

    from aiogram.utils.converters import Discriminator

    class Place(FSMData):
        kind: Literal["place"] = "place"
        lat: float
        lon: float

    class Venue(FSMData):
        kind: Literal["venue"] = "venue"
        lat: float
        lon: float
        title: str | None = None

    class Trip(FSMData):
        place: Annotated[Place | Venue, Discriminator("kind")]

Data stored before the tag was added does not load into such a field.

Stdlib dataclasses work the same way, except :code:`update_data(instance)`: a dataclass does not
record which fields were given, so it raises :code:`TypeError` (use :code:`update_data(Cls, ...)`).

Redis and Mongo store the JSON form (:code:`datetime` as ISO text, :code:`Decimal` as text, nested
models as objects). :class:`~aiogram.fsm.storage.memory.MemoryStorage` keeps the field values
themselves (copied), so values written there with the dict API in JSON form
(:code:`"2026-12-01T10:30:00"`) do not load into a :code:`datetime` field; tests that seed
MemoryStorage with typed data should write it with :code:`set_data(form)`.

.. note::

    The 3.x :code:`FSMData` TypedDict of middleware data keys is
    :class:`~aiogram.dispatcher.middlewares.data.FSMKeysData` in 4.0;
    :code:`aiogram.fsm.data.FSMData` is this class.

Errors
------

Stored data that does not load raises :class:`~aiogram.fsm.data.FSMDataError`. It carries the
stored dict (:code:`raw`) and the failing fields (:code:`errors`), so a handler can reset the
state instead of crashing, for example after a model changed between deploys:

.. code-block:: python

    from aiogram.fsm.data import FSMDataError

    try:
        form = await state.get_data(OrderForm)
    except FSMDataError as error:
        logger.warning("dropping old form data %r: %s", error.raw, error)
        await state.clear()

A typed patch writes first and loads after, so :code:`update_data(Form, qty=2)` before a required
field is stored writes :code:`qty` and raises :code:`FSMDataError`. Give the fields that later
steps fill a default (:code:`address: Address | None = None`). A wrong patch value raises
:class:`~aiogram.utils.converters.ConversionError` and an unknown field name :code:`TypeError`;
neither writes anything.

Changing a model
----------------

The stored data outlives a deploy, so plan model changes:

- **Adding a field**: give it a default; data stored before loads with the default.
- **Removing a field**: nothing to do; the stored key is ignored on load (and kept by
  :code:`update_data`; :code:`set_data(form)` drops it).
- **Renaming a field**: read the old key too, :code:`count: Annotated[int, Key("count", load=("qty",))]`,
  or migrate the stored data yourself; a plain rename makes the old value disappear (or
  :code:`FSMDataError` for a field without a default).
- **Changing a type**: data that no longer converts raises :code:`FSMDataError`; handle it as
  above, or keep a converter that reads both forms.

Adapters
--------

Other model libraries plug in through :class:`~aiogram.fsm.data.DataAdapter`
(:code:`supports`, :code:`load`, :code:`dump`, :code:`dump_fields`). Pass them to the dispatcher;
every :class:`~aiogram.fsm.context.FSMContext` it creates tries them first, then the built-in
ones (:code:`FSMData`, stdlib dataclasses):

.. code-block:: python

    dp = Dispatcher(fsm_data_adapters=[MyAdapter()])

A context built by hand takes them as :code:`FSMContext(storage, key, adapters=[...])`; without
them it has the built-in adapters only. :code:`get_data(Cls)` and :code:`update_data(Cls, ...)`
with a class no adapter supports raise :code:`TypeError`; an object no adapter supports goes to
the dict API, as in 3.x. An adapter's :code:`load` raises :code:`ValueError` for data that does
not load, which the context turns into :code:`FSMDataError`; other exceptions propagate as they
are, so a :code:`__post_init__` check of stored values raises :code:`ValueError` too.

.. autoclass:: aiogram.fsm.data.FSMData
    :members: replace

.. autoclass:: aiogram.fsm.data.FSMDataError

.. autoclass:: aiogram.fsm.data.DataAdapter
    :members:


Read more
=========

.. toctree::

    storages
    strategy
    scene


.. _wiki: https://en.wikipedia.org/wiki/Finite-state_machine

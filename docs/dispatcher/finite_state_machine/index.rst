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
  :code:`feed_update` of the same user and chat) waits forever, because that update queues behind it.
- :code:`Dispatcher(events_isolation=DisabledEventIsolation())` restores the 3.x behaviour, where updates
  of one key may run concurrently.

.. code-block:: python

    from aiogram.fsm.storage.memory import DisabledEventIsolation

    dp = Dispatcher(events_isolation=DisabledEventIsolation())


Read more
=========

.. toctree::

    storages
    strategy
    scene


.. _wiki: https://en.wikipedia.org/wiki/Finite-state_machine

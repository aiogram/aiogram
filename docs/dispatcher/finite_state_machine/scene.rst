.. _Scenes:

=============
Scenes Wizard
=============

.. versionadded:: 3.2

.. warning::

    This feature is experimental and may be changed in future versions.

**aiogram's** basics API is easy to use and powerful,
allowing the implementation of simple interactions such as triggering a command or message
for a response.
However, certain tasks require a dialogue between the user and the bot.
This is where Scenes come into play.

Understanding Scenes
====================

A Scene in **aiogram** is like an abstract, isolated namespace or room that a user can be
ushered into via the code. When a user is within a Scene, most other global commands or
message handlers are bypassed, unless they are specifically designed to function outside of the Scenes.
This helps in creating an experience of focused interactions.
Scenes provide a structure for more complex interactions,
effectively isolating and managing contexts for different stages of the conversation.
They allow you to control and manage the flow of the conversation in a more organized manner.

Scene Lifecycle
---------------

Each Scene can be "entered", "left" or "exited", allowing for clear transitions between different
stages of the conversation.
For instance, in a multi-step form filling interaction, each step could be a Scene -
the bot guides the user from one Scene to the next as they provide the required information.

Scene Listeners
---------------

Scenes have their own hooks which are command or message listeners that only act while
the user is within the Scene.
These hooks react to user actions while the user is 'inside' the Scene,
providing the responses or actions appropriate for that context.
When the user is ushered from one Scene to another, the actions and responses change
accordingly as the user is now interacting with the set of listeners inside the new Scene.
These 'Scene-specific' hooks or listeners, detached from the global listening context,
allow for more streamlined and organized bot-user interactions.


Scene Interactions
------------------

Each Scene is like a self-contained world, with interactions defined within the scope of that Scene.
As such, only the handlers defined within the specific Scene will react to user's input during
the lifecycle of that Scene.


Scene Benefits
--------------

Scenes can help manage more complex interaction workflows and enable more interactive and dynamic
dialogs between the user and the bot.
This offers great flexibility in handling multi-step interactions or conversations with the users.

How to use Scenes
=================

For example we have a quiz bot, which asks the user a series of questions and then displays the results.

Lets start with the data models, in this example simple data models are used to represent
the questions and answers, in real life you would probably use a database to store the data.

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :lines: 25-101
    :caption: Questions list

Then, we need to create a Scene class that will represent the quiz game scene:

.. note::

    Keyword argument passed into class definition describes the scene name - is the same as state of the scene.

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :pyobject: QuizScene
    :emphasize-lines: 1
    :lines: -7
    :caption: Quiz Scene


Also we need to define a handler that helps to start the quiz game:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Start command handler
    :lines: 260-262

Once the scene is defined, we need to register it in the SceneRegistry:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :pyobject: create_dispatcher
    :caption: Registering the scene

So, now we can implement the quiz game logic, each question is sent to the user one by one,
and the user's answer is checked at the end of all questions.

Now we need to write an entry point for the question handler:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Question handler entry point
    :pyobject: QuizScene.on_enter


Once scene is entered, we should expect the user's answer, so we need to write a handler for it,
this handler should expect the text message, save the answer and retake
the question handler for the next question:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Answer handler
    :pyobject: QuizScene.answer

When user answer with unknown message, we should expect the text message again:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Unknown message handler
    :pyobject: QuizScene.unknown_message

When all questions are answered, we should show the results to the user, as you can see in the code below,
we use `await self.wizard.exit()` to exit from the scene when questions list is over in the `QuizScene.on_enter` handler.

Thats means that we need to write an exit handler to show the results to the user:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Show results handler
    :pyobject: QuizScene.on_exit

Also we can implement a actions to exit from the quiz game or go back to the previous question:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Exit handler
    :pyobject: QuizScene.exit

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Back handler
    :pyobject: QuizScene.back

Now we can run the bot and test the quiz game:

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Run the bot
    :lines: 291-

Complete them all

.. literalinclude:: ../../../examples/quiz_scene.py
    :language: python
    :caption: Quiz Example


Scene data and storage
======================

**Scene data is the user's FSM data.** :meth:`~aiogram.fsm.scene.SceneWizard.get_data`, :meth:`~aiogram.fsm.scene.SceneWizard.set_data`
and :code:`FSMContext` in a scene handler read and write the same record as
:code:`FSMContext` in any other handler of that chat and user. A scene with
:code:`reset_data_on_enter=True` clears all of it, not only the keys the scene wrote.
Prefix the keys a scene owns (:code:`"quiz:step"` instead of :code:`"step"`) so that scenes and
regular handlers do not overwrite each other.

**Typed scene data.** A scene is generic in its data type: pass an :code:`FSMData` model (or a
dataclass) as the argument and :meth:`~aiogram.fsm.scene.SceneWizard.get_data` returns that type, for
the type checker and at runtime. :meth:`~aiogram.fsm.scene.SceneWizard.update_data` is then a typed
patch (each field is checked) and returns the merged object; a scene without an argument keeps the
plain dict. The data is still the user's shared FSM data, so keys the model does not declare are
ignored on read and stay in storage, and :class:`~aiogram.fsm.data.FSMDataError` is raised when the
stored data does not load into the model:

.. code-block:: python

    class OrderForm(FSMData):
        item_id: int
        qty: int = 1


    class Order(Scene[OrderForm], state="order"):
        @on.message.enter()
        async def on_enter(self, message: Message) -> None:
            await self.wizard.update_data(item_id=42)

        @on.message()
        async def on_message(self, message: Message) -> None:
            form = await self.wizard.get_data()  # OrderForm
            await self.wizard.update_data(qty=form.qty + 1)

Write :code:`data = OrderForm` in the class body instead of the generic argument when the scene
cannot be generic; it wins when both are given. Only a direct :code:`Scene[OrderForm]` base names
the type: a scene that subclasses your own generic scene (:code:`Sub(Base[OrderForm])`) must set
:code:`data = OrderForm` too. A subclass of a typed scene inherits the type.

**History needs its own storage key.** The scene history (:meth:`~aiogram.fsm.scene.SceneWizard.back`) is kept under
the same storage key with :code:`destiny="scenes_history"`. On Redis and MongoDB the key builder
must include the destiny, or the history overwrites the user's data:

.. code-block:: python

    from aiogram.fsm.storage.base import DefaultKeyBuilder
    from aiogram.fsm.storage.redis import RedisStorage

    storage = RedisStorage.from_url(
        "redis://localhost:6379/0",
        key_builder=DefaultKeyBuilder(with_destiny=True),
    )

**A transition is one batch.** :meth:`~aiogram.fsm.scene.SceneWizard.goto`, :meth:`~aiogram.fsm.scene.SceneWizard.back`,
:meth:`~aiogram.fsm.scene.SceneWizard.leave`, :meth:`~aiogram.fsm.scene.SceneWizard.exit` and
:meth:`~aiogram.fsm.scene.ScenesManager.enter` read the state, data and history in one
:meth:`~aiogram.fsm.storage.base.BaseStorage.get_records` call and stage their writes. The staged
writes are applied with one :meth:`~aiogram.fsm.storage.base.BaseStorage.apply_writes` call before
each :code:`enter`, :code:`leave` or :code:`exit` handler and at the end of the transition, so a
handler always finds the transition's changes in storage. A :code:`goto` on Redis takes two round
trips, or three when the scene being left has a :code:`leave` handler. When a transition raises,
the writes it staged since the last handler are dropped; the ones applied before a handler stay.
A target scene that is not registered is the exception, as in 3.x: the transition keeps what it
did before resolving it (the exit of the active scene, the history snapshot of :code:`goto`,
the rollback of :code:`back`) and then raises :class:`~aiogram.exceptions.SceneException`.
The batch is not atomic across keys: the event isolation serialises the updates of one key.

**Actions bypass the target scene's middlewares.** An :code:`enter`, :code:`leave` or
:code:`exit` action handler is called directly by the transition, not through the event
observers, so the router middlewares of the target scene do not run for it
(`#1672 <https://github.com/aiogram/aiogram/issues/1672>`_,
`#1687 <https://github.com/aiogram/aiogram/issues/1687>`_). The data of the update that
started the transition is passed on, extended with the keyword arguments of the transition call.

**Waiting inside a scene handler.** Scene handlers run under the event isolation of their key
like any other handler: wrap a long wait in
:meth:`~aiogram.fsm.context.FSMContext.release_isolation` (*Event isolation* in :ref:`Finite State Machine`)
and read the state again afterwards.

**A missing action warns.** When a scene defines an action for some update types but not for
the one that triggered the transition (:code:`@on.callback_query.enter()` only, entered from a
message), the action is skipped and a :class:`RuntimeWarning` is emitted, once per scene, action
and update type. A scene that defines no handler for an action at all stays silent.


Components
==========

- :class:`aiogram.fsm.scene.Scene` - represents a scene, contains handlers
- :class:`aiogram.fsm.scene.SceneRegistry` - container for all scenes in the bot, used to register scenes and resolve them by name
- :class:`aiogram.fsm.scene.ScenesManager` - manages scenes for each user, used to enter, leave and resolve current scene for user
- :class:`aiogram.fsm.scene.SceneConfig` - scene configuration, used to configure scene
- :class:`aiogram.fsm.scene.SceneWizard` - scene wizard, used to interact with user in scene from active scene handler
- Markers - marker for scene handlers, used to mark scene handlers


.. autoclass:: aiogram.fsm.scene.Scene
    :members:

.. autoclass:: aiogram.fsm.scene.SceneRegistry
    :members:

.. autoclass:: aiogram.fsm.scene.ScenesManager
    :members:

.. autoclass:: aiogram.fsm.scene.SceneConfig
    :members:

.. autoclass:: aiogram.fsm.scene.SceneWizard
    :members:

Markers
-------

Markers are similar to the Router event registering mechanism,
but they are used to mark scene handlers in the Scene class.

It can be imported from :code:`from aiogram.fsm.scene import on` and should be used as decorator.

Allowed event types:

- message
- edited_message
- channel_post
- edited_channel_post
- inline_query
- chosen_inline_result
- callback_query
- shipping_query
- pre_checkout_query
- poll
- poll_answer
- my_chat_member
- chat_member
- chat_join_request

Each event type can be filtered in the same way as in the Router.

Also each event type can be marked as scene entry point, exit point or leave point.

If you want to mark the scene can be entered from message or inline query,
you should use :code:`on.message` or :code:`on.inline_query` marker:

.. code-block:: python

    class MyScene(Scene, name="my_scene"):
        @on.message.enter()
        async def on_enter(self, message: types.Message):
            pass

        @on.callback_query.enter()
        async def on_enter(self, callback_query: types.CallbackQuery):
            pass

.. warning::

    Entry points do not take filters: filters passed to :code:`on.<event>.enter(...)`
    are not checked when the scene is entered, and passing them emits a
    :code:`DeprecationWarning`. Put access checks on the handler that enters the scene instead:

    .. code-block:: python

        router.message.register(MyScene.as_handler(), Command("staff"), IsStaff())


Scene has only three points for transitions:

- enter point - when user enters to the scene
- leave point - when user leaves the scene and the enter another scene
- exit point - when user exits from the scene

How to enter the scene
----------------------

There are several ways to enter a scene in aiogram. Each approach has specific use cases and advantages

1. **Directly using the scene's entry point as a handler:**

   You can convert a scene's entry point to a handler and register it like any other handler:

   .. code-block:: python

       router.message.register(SettingsScene.as_handler(), Command("settings"))

2. **From a regular handler using ScenesManager:**

   Enter a scene from any regular handler by using the ScenesManager:

   .. note::

     When using ScenesManager, you need to explicitly pass all dependencies required by the scene's
     entry point handler as arguments to the enter method.

   .. code-block:: python

       @router.message(Command("settings"))
       async def settings_handler(message: Message, scenes: ScenesManager):
           await scenes.enter(SettingsScene, some_data="data")  # pass additional arguments to the scene

3. **From another scene using After.goto marker:**

   Transition to another scene after a handler is executed using the After marker:

   .. code-block:: python

       class MyScene(Scene, state="my_scene"):

           ...

           @on.message(F.text.startswith("🚀"), after=After.goto(AnotherScene))
           async def on_message(self, message: Message, some_repo: SomeRepository, db: AsyncSession):
               # Persist some data before going to another scene
               await some_repo.save(user_id=message.from_user.id, value=message.text)
               await db.commit()

           ...

4. **Using explicit transition with wizard.goto:**

   For more control over the transition, use the wizard.goto method from within a scene handler:

   .. note::

     Dependencies will be injected into the handler normally and then extended with
     the arguments specified in the goto method.

   .. code-block:: python

       class MyScene(Scene, state="my_scene"):
           ...

           @on.message(F.text.startswith("🚀"))
           async def on_message(self, message: Message):
               # Direct control over when and how to transition
               await self.wizard.goto(AnotherScene, value=message.text)

           ...


Each method offers different levels of control and integration with your application's architecture.
Choose the approach that best fits your specific use case and coding style.

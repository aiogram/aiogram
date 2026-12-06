####################
Dependency injection
####################

Dependency injection is a programming technique that makes a class independent of its dependencies.
It achieves that by decoupling the usage of an object from its creation.
This helps you to follow `SOLID's <https://en.wikipedia.org/wiki/SOLID>`_ dependency
inversion and single responsibility principles.


How it works in aiogram
=======================

For each update :class:`aiogram.dispatcher.dispatcher.Dispatcher` passes handling context data.
Filters and middleware can also make changes to the context.

To access contextual data you should specify corresponding keyword parameter in handler or filter.
For example, to get :class:`aiogram.fsm.context.FSMContext` we do it like that:

.. code-block:: python

    @router.message(ProfileCompletion.add_photo, F.photo)
    async def add_photo(
        message: types.Message, bot: Bot, state: FSMContext
    ) -> Any:
        ... # do something with photo


Injecting own dependencies
==========================

Aiogram provides several ways to complement / modify contextual data.

The first and easiest way is to simply specify the named arguments in
:class:`aiogram.dispatcher.dispatcher.Dispatcher` initialization, polling start methods
or :class:`aiogram.webhook.aiohttp_server.SimpleRequestHandler` initialization if you use webhooks.

.. code-block:: python

    async def main() -> None:
        dp = Dispatcher(..., foo=42)
        return await dp.start_polling(
            bot, bar="Bazz"
        )

Analogy for webhook:

.. code-block:: python

    async def main() -> None:
        dp = Dispatcher(..., foo=42)
        handler = SimpleRequestHandler(dispatcher=dp, bot=bot, bar="Bazz")
        ... # starting webhook

:class:`aiogram.dispatcher.dispatcher.Dispatcher`'s workflow data also can be supplemented
through :code:`workflow_data` before start (:code:`dp["eggs"]` reads it back;
item assignment :code:`dp["eggs"] = ...` is removed in 4.0):

.. code-block:: python

    dp = Dispatcher(...)
    dp.workflow_data["eggs"] = Spam()

The middlewares updates the context quite often.
You can read more about them on this page:

- :ref:`Middlewares <middlewares>`

The last way is to return a dictionary from the filter:

.. literalinclude:: ../../examples/context_addition_from_filter.py

...or using :ref:`MagicFilter <magic-filters>` with :code:`.as_(...)` method.


Parameter resolvers
===================

A parameter annotated :code:`Annotated[T, marker]` can be filled by a *parameter resolver*
instead of the by-name lookup. Resolvers cooperate with kwargs DI: a resolver claims the
parameters whose markers it knows, and every other parameter still gets the context value of
the same name. This is the hook third-party DI containers plug into, without a decorator that
rewrites signatures; the built-in :code:`Depends` (G-02) is built on it.

.. code-block:: python

    from collections.abc import Mapping
    from typing import Annotated, Any

    from aiogram.dispatcher.di import ResolveScope


    class Inject:  # the marker
        def __init__(self, key: str) -> None:
            self.key = key


    class ContainerParam:  # a ResolvedParam
        def __init__(self, container: Container, key: str) -> None:
            self.container, self.key = container, key

        async def resolve(self, scope: ResolveScope, data: Mapping[str, Any]) -> Any:
            return await self.container.get(self.key)


    class ContainerResolver:  # a ParamResolver
        def __init__(self, container: Container) -> None:
            self.container = container

        def claim(self, param, annotation, marker) -> ContainerParam | None:
            if isinstance(marker, Inject):
                return ContainerParam(self.container, marker.key)
            return None  # not ours: the next resolver, then the by-name lookup


    dp.param_resolvers.append(ContainerResolver(container))


    @router.message(Command("me"))
    async def me(message: Message, repo: Annotated[UserRepo, Inject("users")], bot: Bot) -> None:
        ...  # repo comes from the container, bot from the context data

Rules:

- :code:`claim()` is called once per marker when the routing snapshot is compiled, not at
  registration, so :code:`dp.param_resolvers` may change until then. Resolvers are asked in
  order; the first claim of a marker wins. A parameter with markers claimed by two resolvers,
  a claimed positional-only parameter and a claimed first parameter (it receives the event)
  raise :class:`TypeError` at compile (the first :code:`feed_update` or the start of polling).
- :code:`resolve()` is awaited on the event loop for every call, also before a sync handler moves
  to a thread. A claimed parameter gets the resolved value even when the context data has its name;
  a :code:`**kwargs` callable gets all of the data plus the resolved values. Once a parameter is
  claimed, the data of every update also holds the private :code:`_aiogram_resolve_scope` key (the
  update's :class:`~aiogram.dispatcher.di.ResolveScope`), which middlewares and :code:`**kwargs`
  callables see too.
- Resolvers apply to handlers, their filters (functions and :class:`~aiogram.filters.base.Filter`
  classes), observer filters (:code:`router.message.filter(...)`) and :code:`errors` handlers.
  Scene handlers and actions, startup and shutdown callbacks, filters nested in
  :code:`and_f` / :code:`or_f` / :code:`invert_f` and middlewares use the by-name lookup only.
- The marker must be the top-level annotation: :code:`Annotated[T, m] | None` is a plain union.
  With :code:`from __future__ import annotations` a type the module imports only under
  :code:`TYPE_CHECKING` is fine, but the marker must evaluate in the module's namespace: a marker
  that uses a name local to a function leaves the parameter to the by-name lookup, and so does an
  alias such as :code:`AnswerDep = Annotated[int, Answer()]` imported only under :code:`TYPE_CHECKING`.
- A change to :code:`dp.param_resolvers` applies to the next :code:`feed_update`; a running
  polling loop sees it after :code:`runner.refresh()` or a restart. :code:`errors` handlers are the
  exception: like the rest of the error path, they are compiled when an error is routed, from the
  dispatcher's current configuration.

.. automodule:: aiogram.dispatcher.di
    :members: ParamResolver, ResolvedParam, ResolveScope


Using type hints
================

.. note::

    Type-hinting middleware data is optional and is not required for the correct operation of the dispatcher.
    However, it is recommended to use it to improve the readability of the code.

Keys become available at different points of an update's path, so
:mod:`aiogram.dispatcher.middlewares.data` has one :class:`~typing.TypedDict` per point:

.. list-table::
    :header-rows: 1

    * - Type
      - Use it in
      - Adds
    * - :class:`~aiogram.dispatcher.middlewares.data.OuterData`
      - :code:`dp.update` outer middlewares; also filters, inner middlewares and handlers registered
        on :code:`dp.update` itself, and :code:`errors` handlers
      - :code:`dispatcher`, :code:`bot`, :code:`event_context`; :code:`bots` (polling only) and
        :code:`fsm_storage` (unless :code:`disable_fsm=True`) are optional
    * - :class:`~aiogram.dispatcher.middlewares.data.RouterOuterData`
      - router-level outer middlewares (:code:`router.message.outer_middleware`)
      - :code:`event_update`, :code:`event_router`; :code:`state` and :code:`raw_state` are optional
    * - :class:`~aiogram.dispatcher.middlewares.data.MiddlewareData`
      - inner middlewares, filters and handlers of the event observers (:code:`router.message`, ...)
      - :code:`handler`; :code:`i18n` and :code:`i18n_middleware` are optional (set by the i18n middleware with its default keys)

The :code:`dp.update` observer runs before the update is routed, and :code:`errors` handlers receive the
data of the failed update's outer middlewares, so neither gets :code:`event_update` (nor, on :code:`dp.update`,
:code:`event_router`): annotate them with :class:`~aiogram.dispatcher.middlewares.data.OuterData` and read
the other keys with :code:`.get`.

Required keys are always there, so :code:`data["bot"]` type-checks without narrowing; optional keys are read
with :code:`data.get(...)`. A key the type doesn't have is a type error, e.g. :code:`data["handler"]` in an
outer middleware.

The built-in FSM middleware is itself a :code:`dp.update` outer middleware, so outer middlewares registered
after it can see :code:`state` and :code:`raw_state` at runtime; :class:`~aiogram.dispatcher.middlewares.data.OuterData` leaves them out because
that depends on registration order. Read them with :code:`data.get("state")` there.

Extend the type with the keys your own middlewares add and use it through :pep:`692` in a handler:

.. code-block:: python

    from typing import Unpack

    from aiogram.dispatcher.middlewares.data import MiddlewareData


    class AppData(MiddlewareData):  # inner data: handlers, filters, inner middlewares
        db: Database                # set by your outer middleware


    @router.message(Command("start"))
    async def start(message: Message, **kw: Unpack[AppData]) -> None:
        await kw["db"].touch(message.chat.id)  # kw["bot"] is a Bot, kw["db"] a Database

In a middleware, pass the type to the context: :code:`BaseMiddleware[Message, AppData]` with
:code:`async def __call__(self, ctx: MiddlewareContext[Message, AppData])` types :code:`ctx.data` as
:code:`AppData` (see :ref:`middlewares <middlewares>`).

.. note::

    The 3.x :code:`FSMData` TypedDict is renamed :class:`~aiogram.dispatcher.middlewares.data.FSMKeysData`;
    :code:`DispatcherData`, :code:`UserContextData` and :code:`I18nData` are removed (AG4059).


Available context data types
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. autoclass:: aiogram.dispatcher.middlewares.data.OuterData
    :members:
    :undoc-members:
    :member-order: bysource

.. autoclass:: aiogram.dispatcher.middlewares.data.RouterOuterData
    :members:
    :undoc-members:
    :member-order: bysource

.. autoclass:: aiogram.dispatcher.middlewares.data.MiddlewareData
    :members:
    :undoc-members:
    :member-order: bysource

.. autoclass:: aiogram.dispatcher.middlewares.data.FSMKeysData
    :members:
    :undoc-members:
    :member-order: bysource

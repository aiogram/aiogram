.. _middlewares:

===========
Middlewares
===========

**aiogram** provides powerful mechanism for customizing event handlers via middlewares.

Middlewares in bot framework seems like Middlewares mechanism in web-frameworks
like `aiohttp <https://docs.aiohttp.org/en/stable/web_advanced.html#aiohttp-web-middlewares>`_,
`fastapi <https://fastapi.tiangolo.com/tutorial/middleware/>`_,
`Django <https://docs.djangoproject.com/en/3.0/topics/http/middleware/>`_ or etc.)
with small difference - here is implemented three layers of middlewares (before filters,
after filters, and per handler).

.. note::

    Middleware is function that triggered on every event received from
    Telegram Bot API in many points on processing pipeline.

Base theory
===========

As many books and other literature in internet says:

   Middleware is reusable software that leverages patterns and frameworks to bridge
   the gap between the functional requirements of applications and the underlying operating systems,
   network protocol stacks, and databases.

Middleware can modify, extend or reject processing event in many places of pipeline.

Basics
======

Middleware instance can be applied for every type of Telegram Event (Update, Message, etc.) in
three places

1. Outer scope - before processing filters (:code:`<router>.<event>.outer_middleware(...)`)
2. Inner scope - after processing filters but before handler (:code:`<router>.<event>.middleware(...)`)
3. Per handler - inside the inner scope, for one handler only
   (:code:`@<router>.<event>(..., middlewares=[...])`)

.. note::

    An outer middleware of a router runs only for event types that the router, or a router
    included in it, has a handler for. A router without a :code:`message` handler anywhere in its
    subtree does not call its :code:`message` outer middlewares, so they can neither prepare data
    nor stop the update there. :code:`dispatcher.update` outer middlewares run for every update.

.. image:: ../_static/basics_middleware.png
    :alt: Middleware basics

.. attention::

    Middleware should be subclass of :code:`BaseMiddleware` (:code:`from aiogram import BaseMiddleware`) or any async callable
    that takes one argument, the :class:`~aiogram.dispatcher.middlewares.base.MiddlewareContext`.

The middleware context
======================

A middleware is called with one :class:`~aiogram.dispatcher.middlewares.base.MiddlewareContext`
per run of its chain:

- :code:`ctx.event` is the event (an :class:`~aiogram.types.update.Update` for
  :code:`dispatcher.update`, a :class:`~aiogram.types.message.Message` for :code:`router.message`, ...);
- :code:`ctx.data` is the data dict handlers and filters receive as keyword arguments;
- :code:`await ctx.next()` runs the rest of the chain, then the handler (or, for an outer
  middleware, the filters and handlers of the router), and returns the result.

A middleware stops the event by returning without calling :code:`ctx.next()`. It can call
:code:`ctx.next()` again after it returns: the rest of the chain runs again. It replaces the event
or the data for the rest of the chain by assigning :code:`ctx.event` / :code:`ctx.data` before
:code:`ctx.next()`. Calling :code:`ctx.next()` concurrently on one context is not supported.

.. autoclass:: aiogram.dispatcher.middlewares.base.MiddlewareContext
    :members: event, data, next
    :special-members: __init__

.. autoclass:: aiogram.dispatcher.middlewares.base.BaseMiddleware
    :members:
    :show-inheritance:
    :member-order: bysource
    :special-members: __call__
    :undoc-members: True

:code:`BaseMiddleware` is generic: :code:`BaseMiddleware[Message, AppData]` types
:code:`ctx.event` as :class:`~aiogram.types.message.Message` and :code:`ctx.data` as
:code:`AppData`, a :class:`~typing.TypedDict` built on the data types of
:doc:`dependency injection <dependency_injection>`
(:class:`~aiogram.dispatcher.middlewares.data.MiddlewareData` for inner and per-handler
middlewares, :class:`~aiogram.dispatcher.middlewares.data.RouterOuterData` for a router's outer
middlewares, :class:`~aiogram.dispatcher.middlewares.data.OuterData` for :code:`dispatcher.update`).
The type arguments only guide the type checker.


Examples
========

Class-based
-----------
.. code-block:: python

    from typing import Any

    from aiogram import BaseMiddleware
    from aiogram.dispatcher.middlewares.base import MiddlewareContext
    from aiogram.dispatcher.middlewares.data import MiddlewareData
    from aiogram.types import Message


    class CounterData(MiddlewareData):
        counter: int


    class CounterMiddleware(BaseMiddleware[Message, CounterData]):
        def __init__(self) -> None:
            self.counter = 0

        async def __call__(self, ctx: MiddlewareContext[Message, CounterData]) -> Any:
            self.counter += 1
            ctx.data["counter"] = self.counter
            return await ctx.next()

and then

.. code-block:: python3

    router = Router()
    router.message.middleware(CounterMiddleware())


Function-based
--------------

.. code-block:: python3

    @dispatcher.update.outer_middleware()
    async def database_transaction_middleware(ctx: MiddlewareContext[Update, OuterData]) -> Any:
        async with database.transaction():
            return await ctx.next()


Testing a middleware
--------------------

Create the context yourself; its third argument is what runs after the middleware:

.. code-block:: python3

    async def handler(event, data):
        return data["counter"]

    assert await CounterMiddleware()(MiddlewareContext(message, {}, handler)) == 1


Order and anchors
=================

Middlewares of one observer run in registration order, the first registered outermost.
:code:`before=` and :code:`after=` place a middleware relative to another one of the same list:
a middleware class (its first registered instance, subclasses included) or a registered
middleware object. This is how a middleware goes between the built-in ones of
:code:`dispatcher.update` (:class:`~aiogram.dispatcher.middlewares.error.ErrorsMiddleware`,
:class:`~aiogram.dispatcher.middlewares.user_context.UserContextMiddleware`,
:class:`~aiogram.fsm.middleware.FSMContextMiddleware`, registered in that order):

.. code-block:: python3

    from aiogram.fsm.middleware import FSMContextMiddleware

    @dispatcher.update.outer_middleware(before=FSMContextMiddleware)
    async def ban_check(ctx: MiddlewareContext[Update, OuterData]) -> Any:
        # ctx.data["event_context"] is set already, the FSM lock is not taken yet
        if is_banned(ctx.data["event_context"].user_id):
            return None
        return await ctx.next()

    router.message.middleware(Throttle(), after=AuthMiddleware)

- Anchors relate the middlewares of one list: outer and inner middlewares are separate lists,
  and so are the observers and the routers.
- Middlewares no anchor relates keep their registration order; without anchors the order is the
  registration order.
- Iterating a manager (:code:`list(router.message.middleware)`) gives the execution order; it
  resolves the anchors, so it raises the same :class:`ValueError` when one is missing.
- The anchors are resolved when the routing table is compiled and when the dispatcher starts. An
  anchor that is not registered, or anchors that form a cycle, raise :class:`ValueError` naming
  the middleware, the anchor and the observer (:code:`... form a cycle: A -> B -> A`).


Per-handler middlewares
=======================

.. code-block:: python3

    @router.message(Command("report"), middlewares=[Throttle(rate=2)])
    async def report(message: Message) -> None: ...

    router.message.register(report, Command("report"), middlewares=[Throttle(rate=2)])

Per-handler middlewares take the same context. They run inside the inner middlewares of every
router on the handler's path, in list order, and only once the handler's filters pass. Flags and
:func:`~aiogram.dispatcher.flags.get_flag` work there as in inner middlewares.


Data seen by the next handler
=============================

When a handler raises :class:`~aiogram.dispatcher.event.bases.SkipHandler`, the next handler of
the same router gets the same data dict the skipped one had: what the skipped handler's filters
returned and what inner middlewares wrote stay visible there. A filter whose handler did not match
(a later filter returned :code:`False`) leaves nothing behind.


Facts
=====

1. Middlewares from outer scope will be called on every incoming event
2. Middlewares from inner scope will be called only when filters pass
3. Inner middlewares is always calls for :class:`aiogram.types.update.Update` event type in due to all incoming updates going to specific event type handler through built in update handler


Migrating from aiogram 3.x
==========================

A 3.x middleware takes :code:`(handler, event, data)`. It still works for one deprecation window,
with a :code:`DeprecationWarning` at registration (AG4072):

.. code-block:: python3

    # 3.x
    async def my_middleware(handler, event, data):
        data["key"] = "value"
        return await handler(event, data)

    # 4.x
    async def my_middleware(ctx):
        ctx.data["key"] = "value"
        return await ctx.next()

- :code:`await handler(other_event, other_data)` becomes :code:`ctx.event = other_event`,
  :code:`ctx.data = other_data`, then :code:`await ctx.next()`.
- A subclass of a built-in middleware (:code:`CallbackAnswerMiddleware`,
  :code:`ChatActionMiddleware`, the i18n middlewares, :code:`FSMContextMiddleware`) that overrides
  :code:`__call__(self, handler, event, data)` and calls :code:`super().__call__(...)` has to be
  ported: the built-ins take the context now.
- :code:`MiddlewareManager.wrap_middlewares` is removed (AG4073): the chains are built when the
  routing table is compiled.

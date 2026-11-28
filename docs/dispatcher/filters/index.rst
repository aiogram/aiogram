.. _Filtering events:

================
Filtering events
================

Filters is needed for routing updates to the specific handler.
Searching of handler is always stops on first match set of filters are pass.
By default, all handlers has empty set of filters, so all updates will be passed to first handler that has empty set of filters.

*aiogram* has some builtin useful filters or you can write own filters.

Builtin filters
===============

Here is list of builtin filters:

.. toctree::
    :maxdepth: 1

    command
    chat_member_updated
    magic_filters
    magic_data
    callback_data
    exception

Writing own filters
=========================

Filters can be:

- Asynchronous function (:code:`async def my_filter(*args, **kwargs): pass`)
- Synchronous function (:code:`def my_filter(*args, **kwargs): pass`)
- Anonymous function (:code:`lambda event: True`)
- Any awaitable object
- Subclass of :class:`aiogram.filters.base.Filter`
- Instances of :ref:`MagicFilter <magic-filters>`

and should return bool or dict.
If the dictionary is passed as result of filter - resulted data will be propagated to the next
filters and handler as keywords arguments.

A filter must either be declared with :code:`async def` (or be an object with an
:code:`async def __call__`, like :class:`aiogram.filters.base.Filter`), or be synchronous and
return a bool or a dict. aiogram does not await the result of a synchronous callable: a filter
that returns a coroutine or any other awaitable, such as :code:`lambda event: check(event)` where
:code:`check` is async, raises :code:`TypeError`. Write it as :code:`async def` instead.

.. note::

    The same applies to wrappers. :code:`functools.partial(async_fn)` works, but a
    :code:`functools.partial` over an object with an async :code:`__call__` (for example a
    :class:`Filter` instance) and an :code:`async def` wrapper around a synchronous function
    built with :code:`functools.wraps` (for example :code:`aiofiles.os.wrap`) are called as
    synchronous functions, so they also raise :code:`TypeError`. Wrap such filters in a plain
    :code:`async def` function.

Synchronous filters run on the event loop
-----------------------------------------

A synchronous filter runs on the event loop thread, without a thread hop (sync *handlers*
still run in a worker thread). A filter that does I/O or heavy work would stall every other
update, so mark it with :func:`aiogram.filters.blocking`, or move all sync filters of a
dispatcher to threads:

.. code-block:: python

    from aiogram import Dispatcher
    from aiogram.filters import SyncFilterMode, blocking, inline

    dp = Dispatcher()
    dp.message.register(handler, blocking(slow_lookup))  # this filter runs in a thread

    dp = Dispatcher(sync_filters=SyncFilterMode.THREAD)  # every sync filter runs in a thread
    dp.message.register(handler, inline(is_text))        # ... except this one

:code:`blocking()` and :code:`inline()` take a lambda, a function, a
:class:`~aiogram.filters.base.Filter` instance or a magic filter, and raise :code:`TypeError`
for an :code:`async` callable. A filter nested in :func:`~aiogram.filters.and_f`,
:func:`~aiogram.filters.or_f` or :func:`~aiogram.filters.invert_f` runs in a thread unless it
is marked :code:`inline()`.

When a filter returns a dict that overwrites an existing key of the handler data, aiogram
emits a :code:`RuntimeWarning` once per filter and key; the later value still wins.

Base class for own filters
--------------------------

.. autoclass:: aiogram.filters.base.Filter
    :members: __call__,update_handler_flags
    :member-order: bysource
    :undoc-members: False

Own filter example
------------------

For example if you need to make simple text filter:

.. literalinclude:: ../../../examples/own_filter.py

.. _combining-filters:

Combining Filters
=================

In general, all filters can be combined in two ways


Recommended way
---------------

If you specify multiple filters in a row, it will be checked with an "and" condition:

.. code-block:: python

    @<router>.message(F.text.startswith("show"), F.text.endswith("example"))


Also, if you want to use two alternative ways to run the same handler ("or" condition)
you can register the handler twice or more times as you like

.. code-block:: python

    @<router>.message(F.text == "hi")
    @<router>.message(CommandStart())


Also sometimes you will need to invert the filter result, for example you have an *IsAdmin* filter
and you want to check if the user is not an admin

.. code-block:: python

    @<router>.message(~IsAdmin())


Another possible way
--------------------

An alternative way is to combine using special functions (:func:`and_f`, :func:`or_f`, :func:`invert_f` from :code:`aiogram.filters` module):

.. code-block:: python

    and_f(F.text.startswith("show"), F.text.endswith("example"))
    or_f(F.text(text="hi"), CommandStart())
    invert_f(IsAdmin())
    and_f(<A>, or_f(<B>, <C>))

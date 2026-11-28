.. _magic-filters:

=============
Magic filters
=============

.. note::

    This page still in progress. Has many incorrectly worded sentences.

Is external package maintained by *aiogram* core team.

By default installs with *aiogram* and also is available on `PyPi - magic-filter <https://pypi.org/project/magic-filter/>`_.
That's mean you can install it and use with any other libraries and in own projects without depending *aiogram* installed.

Usage
=====

The **magic_filter** package implements class shortly named :class:`magic_filter.F` that's mean :code:`F` can be imported from :code:`aiogram` or :code:`magic_filter`. :class:`F` is alias for :class:`MagicFilter`.

.. note::

    Note that *aiogram* has an small extension over magic-filter and if you want to use this extension you should import magic from *aiogram* instead of *magic_filter* package

The :class:`MagicFilter` object is callable, supports :ref:`some actions <magic-filter-possible-actions>`
and memorize the attributes chain and the action which should be checked on demand.

So that's mean you can chain attribute getters, describe simple data validations
and then call the resulted object passing single object as argument,
for example make attributes chain :code:`F.foo.bar.baz` then add
action ':code:`F.foo.bar.baz == 'spam'` and then call the resulted object - :code:`(F.foo.bar.baz == 'spam').resolve(obj)`

.. _magic-filter-possible-actions:

Possible actions
================

Magic filter object supports some of basic logical operations over object attributes

Exists or not None
------------------

Default actions.

.. code-block:: python

    F.photo  # lambda message: message.photo

Equals
------

.. code-block:: python

    F.text == 'hello'  # lambda message: message.text == 'hello'
    F.from_user.id == 42  # lambda message: message.from_user.id == 42
    F.text != 'spam'  # lambda message: message.text != 'spam'

Is one of
---------

Can be used as method named :code:`in_` or as matmul operator :code:`@` with any iterable

.. code-block:: python

    F.from_user.id.in_({42, 1000, 123123})  # lambda query: query.from_user.id in {42, 1000, 123123}
    F.data.in_({'foo', 'bar', 'baz'})  # lambda query: query.data in {'foo', 'bar', 'baz'}

Contains
--------

.. code-block:: python

    F.text.contains('foo')  # lambda message: 'foo' in message.text

String startswith/endswith
--------------------------

Can be applied only for text attributes

.. code-block:: python

    F.text.startswith('foo')  # lambda message: message.text.startswith('foo')
    F.text.endswith('bar')  # lambda message: message.text.startswith('bar')

Regexp
------

.. code-block:: python

    F.text.regexp(r'Hello, .+')  # lambda message: re.match(r'Hello, .+', message.text)

Custom function
---------------

Accepts any synchronous callable. Callback will be called when filter checks result.
Async functions are not supported here, because magic filters never await anything.
Use an async function filter instead.

.. code-block:: python

    F.chat.func(lambda chat: chat.id == -42)  # lambda message: (lambda chat: chat.id == -42)(message.chat)

Inverting result
----------------

Any of available operation can be inverted by bitwise inversion - :code:`~`

.. code-block:: python

    ~F.text  # lambda message: not message.text
    ~F.text.startswith('spam')  # lambda message: not message.text.startswith('spam')

Combining
---------

All operations can be combined via bitwise and/or operators - :code:`&`/:code:`|`

.. code-block:: python

    (F.from_user.id == 42) & (F.text == 'admin')
    F.text.startswith('a') | F.text.endswith('b')
    (F.from_user.id.in_({42, 777, 911})) & (F.text.startswith('!') | F.text.startswith('/')) & F.text.contains('ban')


Attribute modifiers - string manipulations
------------------------------------------

Make text upper- or lower-case

Can be used only with string attributes.

.. code-block:: python

    F.text.lower() == 'test'  # lambda message: message.text.lower() == 'test'
    F.text.upper().in_({'FOO', 'BAR'})  # lambda message: message.text.upper() in {'FOO', 'BAR'}
    F.text.len() == 5  # lambda message: len(message.text) == 5


Get filter result as handler argument
-------------------------------------

This part is not available in *magic-filter* directly but can be used with *aiogram*

.. code-block:: python

    from aiogram import F

    ...

    @router.message(F.text.regexp(r"^(\d+)$").as_("digits"))
    async def any_digits_handler(message: Message, digits: Match[str]):
        await message.answer(html.quote(str(digits)))

:code:`.as_()` only decides whether there is a value to pass on, it is not a check:

- :code:`None` and empty collections (:code:`""`, :code:`[]`, :code:`{}`, ...) mean "no value":
  the filter does not match;
- any other value, including :code:`False`, :code:`0` and :code:`0.0`, is a match, and the
  handler receives it as the named argument.

So a comparison or a combination such as :code:`(F.from_user.id == ADMIN_ID) & F.text` that
evaluates to :code:`False` **still matches** when :code:`.as_()` is applied to it as a whole,
and the handler receives :code:`False`. Keep the check and the value apart instead:

.. code-block:: python

    # the check rejects; .as_() only names the value
    @router.message(F.from_user.id == ADMIN_ID, F.text.as_("text"))
    # or, in one expression, apply .as_() to the value operand only
    @router.message((F.from_user.id == ADMIN_ID) & F.text.as_("text"))

If you do want :code:`False` itself to reject, turn it into :code:`None` before :code:`.as_()`:

.. code-block:: python

    F.from_user.is_premium.func(lambda value: None if value is False else value).as_("premium")

Usage in *aiogram*
==================

.. code-block:: python

    @router.message(F.text == 'hello')
    @router.inline_query(F.data == 'button:1')
    @router.message(F.text.startswith('foo'))
    @router.message(F.content_type.in_({'text', 'sticker'}))
    @router.message(F.text.regexp(r'\d+'))

    ...

    # Many others cases when you will need to check any of available event attribute

Magic filters run on the event loop
-----------------------------------

*aiogram* resolves magic filters directly on the event loop, without a worker thread,
because a check such as :code:`F.text == 'hello'` only reads attributes.
A function called through :code:`.func(...)` runs on the loop too, so it must not block:
wrap a filter that calls blocking code (a database driver, a file read, :code:`time.sleep`)
in :func:`aiogram.filters.blocking` to run it in a worker thread:

.. code-block:: python

    from aiogram.filters import blocking

    @router.message(blocking(F.from_user.id.func(load_user_from_sqlite)))

Plain synchronous filter functions and synchronous handlers already run in a thread,
so :code:`blocking()` changes nothing for them. It rejects async callables with :code:`TypeError`.

.. autofunction:: aiogram.filters.blocking

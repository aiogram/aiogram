.. _flags:

=====
Flags
=====

Flags is a markers for handlers that can be used in `middlewares <#use-in-middlewares>`_
or special `utilities <#use-in-utilities>`_ to make classification of the handlers.

Flags can be added to the handler via `decorators <#via-decorators>`_,
`handlers registration <#via-handler-registration-method>`_ or
`filters <#via-filters>`_.

Via decorators
==============

For example mark handler with `chat_action` flag

.. code-block:: python

    from aiogram import flags

    @flags.chat_action
    async def my_handler(message: Message)

Or just for rate-limit or something else

.. code-block:: python

    from aiogram import flags

    @flags.rate_limit(rate=2, key="something")
    async def my_handler(message: Message)

Via handler registration method
===============================

.. code-block:: python

    @router.message(..., flags={'chat_action': 'typing', 'rate_limit': {'rate': 5}})

Via filters
===========

.. code-block:: python

    class Command(Filter):
        ...

        def update_handler_flags(self, flags: Dict[str, Any]) -> None:
            commands = flags.setdefault("commands", [])
            commands.append(self)



Via routers
===========

A router's flags are inherited by its handlers and by the handlers of the routers included in it:

.. code-block:: python

    dp = Dispatcher(flags={"rate_limit": {"rate": 1}})
    admin = Router(name="admin", flags={"rate_limit": {"rate": 5}, "admin": True})

    @admin.message(Command("ban"), flags={"chat_action": "typing"})
    async def ban(message: Message, handler: HandlerObject) -> None:
        # handler.flags == {"rate_limit": {"rate": 5}, "admin": True,
        #                   "chat_action": "typing", "commands": [Command("ban")]}
        ...

The flags are merged from the outermost router (the dispatcher) to the innermost, then the
handler's own flags (decorators, ``flags=``, filters); the nearest value wins. A value is replaced
whole, dictionaries are not merged key by key. For a router included in several parents
(:ref:`Reusing a router`) the merge is done per path, so the same handler can see different flags
in different dispatchers.

``data["handler"]`` is a copy of the registered handler object with the merged flags; the
registered object (``router.message.handlers``) keeps only its own flags.

Typed flags
===========

A flag can be declared as a *spec*: a class that :func:`~aiogram.dispatcher.flags.flag_spec` turns into
a frozen dataclass and registers under its snake-case name (:code:`Throttle` -> :code:`throttle`)
or under :code:`name=`. Names are unique in the process, a second spec with the same name raises
:class:`ValueError`.

.. code-block:: python

    from aiogram import FlagSpec, Router, flag_spec, flags
    from aiogram.dispatcher.flags import get_flag

    @flag_spec
    class Throttle(FlagSpec):  # the base class only helps type checkers
        rate: float
        key: str = "user"

    @Throttle(rate=1)  # an instance is a handler decorator
    async def handler(message: Message) -> None: ...

    @flags.throttle(rate=1)  # the same: validated against Throttle when the line runs
    async def other(message: Message) -> None: ...

    router = Router(flags=[Throttle(rate=2)])  # or {"throttle": Throttle(rate=2)}

    async def middleware(handler, event, data):
        throttle = get_flag(data, Throttle)  # Throttle | None
        ...

``flags.throttle(rat=1)`` raises :class:`TypeError` once ``Throttle`` is registered, so import
the module that declares the spec before the modules that use it: until then the name is a plain
flag. The stored value is the spec instance, :code:`get_flag(data, "throttle")` returns it too and
:func:`~aiogram.dispatcher.flags.check_flags` sees its fields (:code:`F.throttle.rate == 1`).
:code:`get_flag(data, Throttle)` raises :class:`TypeError` when the flag holds something else
(for example a dict from :code:`flags={"throttle": {...}}`). Plain string flags and names without a
spec work as before, and the router merge above applies to specs as to any value.

Use in middlewares
==================

.. automodule:: aiogram.dispatcher.flags
    :members: flag_spec, FlagSpec, extract_flags, get_flag, check_flags


Example in middlewares
----------------------

.. code-block:: python

    async def my_middleware(handler, event, data):
        typing = get_flag(data, "typing")  # Check that handler marked with `typing` flag
        if not typing:
            return await handler(event, data)

        async with ChatActionSender.typing(chat_id=event.chat.id):
            return await handler(event, data)

Use in utilities
================

For example you can collect all registered commands with handler description and then it can be used for generating commands help

.. code-block:: python

    def collect_commands(router: Router) -> Generator[Tuple[Command, str], None, None]:
        for handler in router.message.handlers:
            if "commands" not in handler.flags:  # ignore all handler without commands
                continue
            # the Command filter adds the flag with list of commands attached to the handler
            for command in handler.flags["commands"]:
                yield command, handler.callback.__doc__ or ""
        # Recursively extract commands from nested routers
        for sub_router in router.sub_routers:
            yield from collect_commands(sub_router)

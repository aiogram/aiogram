from __future__ import annotations

import functools
import warnings
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar, overload

from aiogram.dispatcher.snapshot import EpochList
from aiogram.utils._middleware_order import Anchor, Entry, name, required_positional, resolve

from .base import MiddlewareContext

if TYPE_CHECKING:
    from aiogram.dispatcher.router import Router

__all__ = (
    "Anchor",
    "MiddlewareCall",
    "MiddlewareManager",
    "adapt_middleware",
    "adapt_middlewares",
)

M = TypeVar("M")
MiddlewareCall = Callable[[MiddlewareContext[Any, Any]], Any]
"""What a chain runs: ``async (ctx) -> result``."""

_LEGACY_ARGUMENTS = 3  # handler, event, data


class _LegacyMiddleware:
    """Runs a 3.x ``(handler, event, data)`` middleware in a ``(ctx)`` chain."""

    __slots__ = ("middleware",)

    def __init__(self, middleware: Any) -> None:
        self.middleware = middleware

    async def __call__(self, ctx: MiddlewareContext[Any, Any]) -> Any:
        # Each handler call runs on its own fork of the context, as each 3.x partial was its own
        # call: concurrent calls each run the rest of the chain, and a replaced event or data does
        # not outlive its call. The position is taken now: next() resets it when this returns, and
        # a handler awaited later (in a task) still continues past this middleware.
        handler = functools.partial(_fork_next, ctx, ctx._index)
        return await self.middleware(handler, ctx.event, ctx.data)


async def _fork_next(ctx: MiddlewareContext[Any, Any], index: int, event: Any, data: Any) -> Any:
    return await ctx._fork(index, event, data).next()


def adapt_middleware(middleware: Any, stacklevel: int) -> MiddlewareCall:
    """
    The callable a chain runs for ``middleware``.

    ``(ctx)`` is the protocol; a 3.x ``(handler, event, data)`` middleware gets an adapter and an
    AG4072 :class:`DeprecationWarning`, with ``stacklevel`` as the caller would pass it to
    :func:`warnings.warn`.
    """
    required = required_positional(middleware)
    if required == 1:
        return middleware  # type: ignore[no-any-return]
    if required == _LEGACY_ARGUMENTS:
        # ponytail: plain DeprecationWarning until I-12's AiogramDeprecationWarning lands
        warnings.warn(
            f"AG4072: middleware {name(middleware)} takes the 3.x arguments "
            "(handler, event, data); take one MiddlewareContext instead: "
            "`async def middleware(ctx)` and `await ctx.next()`.",
            DeprecationWarning,
            stacklevel=stacklevel + 1,
        )
        return _LegacyMiddleware(middleware)
    msg = (
        f"middleware {name(middleware)} must take one positional argument, "
        "the MiddlewareContext: `async def middleware(ctx)` (a wrapper needs functools.wraps)"
    )
    raise TypeError(msg)


def adapt_middlewares(middlewares: Iterable[Any] | None) -> tuple[MiddlewareCall, ...]:
    """Per-handler ``middlewares=[...]``: called by ``register`` / ``__call__`` of an observer."""
    if not middlewares:
        return ()
    calls = []
    for middleware in middlewares:  # a loop, not a genexpr: no extra frame for stacklevel
        # this function, register / __call__, caller
        calls.append(adapt_middleware(middleware, stacklevel=3))  # noqa: PERF401
    return tuple(calls)


class MiddlewareManager(Sequence[Any]):
    """
    Outer or inner middlewares of one observer, in execution order (outermost first).

    The order is the registration order, moved by the ``before=`` / ``after=`` anchors. It is
    resolved when the routing table is compiled and reused until the next :meth:`register` /
    :meth:`unregister`.
    """

    def __init__(self, router: Router | None = None, *, label: str = "") -> None:
        """
        :param router: the router whose routing snapshot a change invalidates
        :param label: names the manager in anchor errors (``"<router>.message outer"``)
        """
        self._label = label
        # register / unregister bump the topology epoch through the list (E-03)
        self._entries: list[Entry] = EpochList(router)
        self._order: list[Entry] | None = []
        self._chain: tuple[MiddlewareCall, ...] | None = ()

    def register(
        self,
        middleware: M,
        *,
        before: Anchor | None = None,
        after: Anchor | None = None,
    ) -> M:
        """
        Add a middleware.

        :param middleware: ``async def middleware(ctx: MiddlewareContext)``; a 3.x
            ``(handler, event, data)`` middleware still works, with a deprecation warning
        :param before: run outside this middleware (a class: its first registered instance)
        :param after: run inside this middleware
        :return: the middleware, so this works as a decorator

        Anchors relate the middlewares of this manager only. They are resolved when the routing
        table is compiled (and at startup): a missing anchor or a cycle raises
        :class:`ValueError` there.
        """
        return self._register(middleware, before, after)

    def _register(self, middleware: M, before: Anchor | None, after: Anchor | None) -> M:
        # _register, register / __call__ / decorator, caller
        call = adapt_middleware(middleware, stacklevel=3)
        self._entries.append(Entry(middleware, call, before, after))
        self._order = self._chain = None
        return middleware

    def unregister(self, middleware: Any) -> None:
        for index, entry in enumerate(self._entries):
            if entry.middleware == middleware:
                del self._entries[index]
                self._order = self._chain = None
                return
        msg = f"middleware {name(middleware)} is not registered{self._where}"
        raise ValueError(msg)

    @overload
    def __call__(
        self,
        middleware: None = None,
        *,
        before: Anchor | None = None,
        after: Anchor | None = None,
    ) -> Callable[[M], M]: ...

    @overload
    def __call__(
        self,
        middleware: M,
        *,
        before: Anchor | None = None,
        after: Anchor | None = None,
    ) -> M: ...

    def __call__(
        self,
        middleware: Any = None,
        *,
        before: Anchor | None = None,
        after: Anchor | None = None,
    ) -> Any:
        if middleware is None:
            return lambda m: self._register(m, before, after)
        return self._register(middleware, before, after)

    @property
    def _where(self) -> str:
        return f" on {self._label}" if self._label else ""

    def _resolved(self) -> list[Entry]:
        if self._order is None:
            self._order = resolve(self._entries, "middleware", self._where)
        return self._order

    @property
    def chain(self) -> tuple[MiddlewareCall, ...]:
        """The callables to run, outermost first; resolved again only after a change."""
        if self._chain is None:
            self._chain = tuple(entry.call for entry in self._resolved())
        return self._chain

    @overload
    def __getitem__(self, item: int) -> Any: ...

    @overload
    def __getitem__(self, item: slice) -> Sequence[Any]: ...

    def __getitem__(self, item: int | slice) -> Any:
        order = self._resolved()
        if isinstance(item, slice):
            return [entry.middleware for entry in order[item]]
        return order[item].middleware

    def __len__(self) -> int:
        return len(self._entries)

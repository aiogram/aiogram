from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Generic

from typing_extensions import TypeVar

from aiogram.types import TelegramObject

__all__ = ("BaseMiddleware", "DataT", "EventT", "MiddlewareContext", "Terminal")

EventT = TypeVar("EventT", bound=TelegramObject, default=TelegramObject)
DataT = TypeVar("DataT", default=dict[str, Any])

Terminal = Callable[[Any, Any], Awaitable[Any]]
"""``(event, data) -> result``: what a chain runs after its last middleware."""


class MiddlewareContext(Generic[EventT, DataT]):
    """
    One run of a middleware chain: every middleware of the chain gets the same object.

    A middleware reads :attr:`event` and :attr:`data`, may replace either before :meth:`next`,
    and continues the chain with :code:`await ctx.next()`; returning without it stops the
    chain there. The dispatcher creates one per chain run; a test can create one to call a
    middleware directly: :code:`await middleware(MiddlewareContext(event, data, handler))`.
    """

    __slots__ = ("_chain", "_index", "_terminal", "data", "event")

    def __init__(
        self,
        event: EventT,
        data: DataT,
        terminal: Terminal,
        chain: tuple[Callable[[MiddlewareContext[Any, Any]], Awaitable[Any]], ...] = (),
    ) -> None:
        """
        :param event: the event
        :param data: the data dict of the chain's scope
        :param terminal: ``async (event, data) -> result``, run after the last middleware
        :param chain: the middlewares, outermost first
        """
        #: The event; a middleware may replace it before :meth:`next`
        self.event = event
        #: The data dict of this chain's scope (handlers get it as keyword arguments); a
        #: middleware may write to it or replace it before :meth:`next`
        self.data = data
        self._terminal = terminal
        self._chain = chain
        self._index = 0

    def _fork(self, index: int, event: Any, data: Any) -> MiddlewareContext[Any, Any]:
        """A copy at chain position ``index``, for one call of a 3.x ``handler``."""
        fork: MiddlewareContext[Any, Any] = object.__new__(MiddlewareContext)
        fork.event = event
        fork.data = data
        fork._terminal = self._terminal
        fork._chain = self._chain
        fork._index = index
        return fork

    def next(self) -> Coroutine[Any, Any, Any]:
        """
        Run the rest of the chain, then its terminal (the router body or the handler).

        May be called again after it returns (the rest of the chain runs again); concurrent
        calls on one context are not supported.
        """
        # Not async: the position is taken at the call, so a next() awaited later (in a task,
        # after this middleware returned) still continues past this middleware
        return self._step(self._index)

    async def _step(self, index: int) -> Any:
        chain = self._chain
        if index == len(chain):
            return await self._terminal(self.event, self.data)
        self._index = index + 1
        try:
            return await chain[index](self)
        finally:
            self._index = index


class BaseMiddleware(ABC, Generic[EventT, DataT]):
    """
    Base class of middlewares.

    ``EventT`` types :attr:`MiddlewareContext.event`, ``DataT`` types
    :attr:`MiddlewareContext.data`: a :class:`typing.TypedDict` such as
    :class:`~aiogram.dispatcher.middlewares.data.MiddlewareData` or a subclass of it.
    """

    @abstractmethod
    async def __call__(self, ctx: MiddlewareContext[EventT, DataT]) -> Any:  # pragma: no cover
        """
        Execute middleware

        :param ctx: the event and its data; :code:`await ctx.next()` continues the chain
        :return: the result of the chain (the handler's), or what the middleware returns instead
        """

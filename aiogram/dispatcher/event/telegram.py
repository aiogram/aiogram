from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from aiogram.dispatcher.middlewares.base import MiddlewareContext
from aiogram.dispatcher.middlewares.manager import (
    MiddlewareCall,
    MiddlewareManager,
    adapt_middlewares,
)
from aiogram.dispatcher.snapshot import EpochList, touch
from aiogram.filters.base import Filter
from aiogram.filters.execution import _Marked

from .bases import UNHANDLED, SkipHandler
from .handler import CallbackType, FilterObject, HandlerObject

if TYPE_CHECKING:
    from aiogram.dispatcher.router import Router
    from aiogram.types import TelegramObject


class TelegramEventObserver:
    """
    Event observer for Telegram events

    Here you can register handler with filter.
    This observer will stop event propagation when first handler is pass.
    """

    def __init__(self, router: Router, event_name: str) -> None:
        self.router: Router = router
        self.event_name: str = event_name

        self._handlers: list[HandlerObject] = EpochList(router)

        where = f"{router.name}.{event_name}"
        self.middleware = MiddlewareManager(router, label=f"{where} inner")
        self.outer_middleware = MiddlewareManager(router, label=f"{where} outer")

        # Re-used filters check method from already implemented handler object
        # with dummy callback which never will be used
        self._handler = HandlerObject(callback=lambda: True, filters=[])

    @property
    def handlers(self) -> list[HandlerObject]:
        """Registered handlers; a change applies to the next compiled routing snapshot."""
        return self._handlers

    @handlers.setter
    def handlers(self, value: Iterable[HandlerObject]) -> None:
        self._handlers = EpochList(self.router, value)
        touch(self.router)

    def filter(self, *filters: CallbackType) -> None:
        """
        Register filter for all handlers of this event observer

        :param filters: positional filters
        """
        if self._handler.filters is None:
            self._handler.filters = []
        self._handler.filters.extend([FilterObject(filter_) for filter_ in filters])
        touch(self.router)

    def _resolve_middlewares(self) -> list[MiddlewareCall]:
        middlewares: list[MiddlewareCall] = []
        for router in reversed(tuple(self.router.chain_head)):
            observer = router.observers.get(self.event_name)
            if observer:
                middlewares.extend(observer.middleware.chain)

        return middlewares

    def register(
        self,
        callback: CallbackType,
        *filters: CallbackType,
        flags: dict[str, Any] | None = None,
        middlewares: Iterable[Any] | None = None,
        **kwargs: Any,
    ) -> CallbackType:
        """
        Register event handler

        :param middlewares: per-handler middlewares (D40): they run inside the inner middlewares,
            in list order, only when the handler's filters pass
        """
        return self._register(callback, filters, flags, adapt_middlewares(middlewares), kwargs)

    def _register(
        self,
        callback: CallbackType,
        filters: tuple[CallbackType, ...],
        flags: dict[str, Any] | None,
        middlewares: tuple[MiddlewareCall, ...],
        kwargs: dict[str, Any],
    ) -> CallbackType:
        if kwargs:
            msg = (
                "Passing any additional keyword arguments to the registrar method "
                "is not supported.\n"
                "This error may be caused when you are trying to register filters like in 2.x "
                "version of this framework, if it's true just look at correspoding "
                "documentation pages.\n"
                f"Please remove the {set(kwargs.keys())} arguments from this call.\n"
            )
            raise TypeError(msg)

        if flags is None:
            flags = {}

        for item in filters:
            item = item.fn if isinstance(item, _Marked) else item
            if isinstance(item, Filter):
                item.update_handler_flags(flags=flags)

        self.handlers.append(
            HandlerObject(
                callback=callback,
                filters=[FilterObject(filter_) for filter_ in filters],
                flags=flags,
                middlewares=middlewares,
            ),
        )

        return callback

    def wrap_outer_middleware(
        self,
        callback: Any,
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        """Run the outer middlewares of this observer, then ``callback(event, **data)``."""

        async def terminal(event: Any, data: dict[str, Any]) -> Any:
            return await callback(event, **data)

        return MiddlewareContext(event, data, terminal, self.outer_middleware.chain).next()

    def check_root_filters(self, event: TelegramObject, **kwargs: Any) -> Any:
        return self._handler.check(event, **kwargs)

    async def trigger(self, event: TelegramObject, **kwargs: Any) -> Any:
        """
        Propagate event to handlers and stops propagation on first match.
        Handler will be called when all its filters are pass.
        """
        for handler in self.handlers:
            kwargs["handler"] = handler
            result, data = await handler.check(event, **kwargs)
            if result:
                kwargs.update(data)
                chain = (*self._resolve_middlewares(), *handler.middlewares)
                try:
                    return await MiddlewareContext(event, kwargs, handler.call_event, chain).next()
                except SkipHandler:
                    continue

        return UNHANDLED

    def __call__(
        self,
        *filters: CallbackType,
        flags: dict[str, Any] | None = None,
        middlewares: Iterable[Any] | None = None,
        **kwargs: Any,
    ) -> Callable[[CallbackType], CallbackType]:
        """
        Decorator for registering event handlers
        """
        # Adapted here, so a deprecation warning points at the decorator line
        adapted = adapt_middlewares(middlewares)

        def wrapper(callback: CallbackType) -> CallbackType:
            self._register(callback, filters, flags, adapted, kwargs)
            return callback

        return wrapper

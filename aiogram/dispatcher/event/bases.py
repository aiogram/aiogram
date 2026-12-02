from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, NoReturn, TypeVar
from unittest.mock import sentinel

from aiogram.dispatcher.middlewares.base import BaseMiddleware, MiddlewareContext
from aiogram.types import TelegramObject

MiddlewareEventType = TypeVar("MiddlewareEventType", bound=TelegramObject)
NextMiddlewareType = Callable[[MiddlewareEventType, dict[str, Any]], Awaitable[Any]]
"""``handler`` of a deprecated 3.x ``(handler, event, data)`` middleware."""
MiddlewareType = (
    BaseMiddleware[Any, Any]
    | Callable[[MiddlewareContext[Any, Any]], Awaitable[Any]]
    | Callable[
        [NextMiddlewareType[MiddlewareEventType], MiddlewareEventType, dict[str, Any]],
        Awaitable[Any],
    ]
)
"""A middleware: ``(ctx)``, or the deprecated 3.x ``(handler, event, data)``."""


UNHANDLED = sentinel.UNHANDLED


class SkipHandler(Exception):
    pass


def skip(message: str | None = None) -> NoReturn:
    """
    Raise an SkipHandler
    """
    raise SkipHandler(message or "Event skipped")

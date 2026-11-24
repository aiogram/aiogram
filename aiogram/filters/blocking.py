from collections.abc import Callable
from typing import Any

from magic_filter import MagicFilter


class Blocking:
    """Marks a sync filter or handler that must run in a worker thread (see :func:`blocking`)."""

    __slots__ = ("callback",)

    def __init__(self, callback: Callable[..., Any]) -> None:
        self.callback = callback

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.callback(*args, **kwargs)

    def __repr__(self) -> str:
        return f"blocking({self.callback!r})"


def blocking(callback: Callable[..., Any]) -> Blocking:
    """
    Run a sync filter in a worker thread (:func:`asyncio.to_thread`) instead of on the event loop.

    Magic filters are resolved on the event loop, so wrap one that calls blocking code,
    for example :code:`blocking(F.func(load_from_db))`.
    Sync filter functions and sync handlers already run in a thread in 3.x,
    there the marker changes nothing.

    :raises TypeError: if the callback is async
    """
    if isinstance(callback, Blocking):
        return callback
    if not isinstance(callback, MagicFilter):
        from aiogram.dispatcher.event.handler import CallableObject

        if CallableObject(callback).awaitable:
            msg = f"blocking() expects a sync callable, got async {callback!r}"
            raise TypeError(msg)
    return Blocking(callback)

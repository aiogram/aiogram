"""Where a sync filter runs: :class:`SyncFilterMode`, :func:`inline` and :func:`blocking` (D34)."""

from __future__ import annotations

import inspect
from enum import StrEnum
from typing import Any, TypeVar, cast

from magic_filter.magic import MagicFilter

__all__ = ("SyncFilterMode", "blocking", "inline")

T = TypeVar("T")


class SyncFilterMode(StrEnum):
    """Where a sync filter runs by default (``Dispatcher(sync_filters=...)``)."""

    INLINE = "inline"
    """On the event loop: no thread hop (the default)."""
    THREAD = "thread"
    """In a worker thread (``asyncio.to_thread``), as sync handlers do."""


class _Marked:
    """A filter with its own execution kind; ``FilterObject`` unwraps it."""

    __slots__ = ("fn", "mode")

    def __init__(self, fn: Any, mode: SyncFilterMode) -> None:
        self.fn = fn
        self.mode = mode

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.fn(*args, **kwargs)

    def __repr__(self) -> str:
        return f"{self.mode.value}({self.fn!r})"


def _mark(fn: T, mode: SyncFilterMode) -> T:
    if isinstance(fn, _Marked):
        fn = fn.fn
    # ponytail: a MagicFilter answers any attribute (``__wrapped__`` too), so it is never inspected
    if not isinstance(fn, MagicFilter):
        target = inspect.unwrap(fn)  # type: ignore[arg-type]
        if inspect.iscoroutinefunction(target) or (
            callable(target) and inspect.iscoroutinefunction(type(target).__call__)
        ):
            msg = f"{mode.value}() takes a sync filter, but {fn!r} is async: drop the marker"
            raise TypeError(msg)
    # Typed as the argument so ``blocking(F.x)`` and ``blocking(some_filter)`` stay valid filters
    return cast("T", _Marked(fn, mode))


def inline(fn: T) -> T:
    """Run a sync filter on the event loop whatever ``Dispatcher(sync_filters=...)`` says."""
    return _mark(fn, SyncFilterMode.INLINE)


def blocking(fn: T) -> T:
    """Run a sync filter in a worker thread, for a filter that does I/O or heavy work."""
    return _mark(fn, SyncFilterMode.THREAD)

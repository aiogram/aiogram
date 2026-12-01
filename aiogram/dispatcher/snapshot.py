"""
Routing snapshot lifecycle (D114, PD-18; internal).

A routing snapshot is the immutable :class:`~aiogram.dispatcher.table.DispatchTable` compiled
from a dispatcher. Routers and dispatchers stay ordinary mutable objects; every routing-relevant
mutation calls :func:`touch`, which moves one process-wide topology epoch:

- :meth:`Dispatcher.feed_update <aiogram.dispatcher.dispatcher.Dispatcher.feed_update>` caches
  its snapshot with the epoch it was compiled at and recompiles once the epoch has moved;
- a :class:`SnapshotHolder` (one per Runner) keeps its snapshot until
  :meth:`SnapshotHolder.refresh`. A mutation of an object its snapshot references emits one
  :class:`RuntimeWarning` per (holder, object) and snapshot. Nothing raises.

Mutations reach :func:`touch` through :class:`EpochList` / :class:`EpochDict` (handler, router
and middleware lists, router flags, the PD-18 containers on the dispatcher) and a few explicit
calls (``observer.filter()``, ``SceneRegistry.add``, the dispatcher's compile-input setters).
The snapshot captures structure, not object state: changing a filter or middleware instance
after registration bumps nothing and is visible to every snapshot that shares it.
"""

from __future__ import annotations

import os
import sys
import threading
import warnings
import weakref
from collections.abc import Callable
from types import FrameType
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from .dispatcher import Dispatcher
    from .table import DispatchTable

__all__ = (
    "Capture",
    "EpochDict",
    "EpochList",
    "SnapshotHolder",
    "epoch",
    "register_snapshot_capture",
    "touch",
)

T = TypeVar("T")
K = TypeVar("K")
V = TypeVar("V")

Capture = Callable[["Dispatcher", "DispatchTable"], Any]
"""``(dispatcher, table) -> value``: stored as ``snapshot.captures[name]`` at every compile."""

_PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + os.sep

# ponytail: one lock for the epoch, the holder set and the warned sets; mutations are rare
_lock = threading.Lock()
_epoch = 0
_holders: weakref.WeakSet[SnapshotHolder] = weakref.WeakSet()
_captures: dict[str, Capture] = {}


def epoch() -> int:
    """The process-wide topology epoch."""
    return _epoch


def touch(owner: object) -> None:
    """
    Record a routing-relevant mutation of ``owner`` (call it after the mutation).

    Moves the epoch, then warns the live holders whose snapshot references ``owner``.
    """
    global _epoch  # noqa: PLW0603
    with _lock:
        _epoch += 1
        holders = list(_holders)
    for holder in holders:
        holder._mutated(owner)


def register_snapshot_capture(name: str, capture: Capture) -> None:
    """
    Run ``capture(dispatcher, table)`` at every snapshot compile; the result is ``captures[name]``.

    ``table`` is the compiled routing part (its ``captures`` still empty). An exception from
    ``capture`` fails the compile. Raises :class:`ValueError` when ``name`` is taken by another
    function; the same function (module and qualified name) replaces it, so a module imported
    twice can register again.
    """
    with _lock:
        taken = _captures.get(name)
        if taken is not None and _function_key(taken) != _function_key(capture):
            msg = f"Snapshot capture {name!r} is already registered"
            raise ValueError(msg)
        _captures[name] = capture


def _function_key(function: Callable[..., Any]) -> tuple[str, str]:
    return getattr(function, "__module__", ""), getattr(function, "__qualname__", repr(function))


def _run_captures(dispatcher: Dispatcher, table: DispatchTable) -> dict[str, Any]:
    with _lock:
        captures = list(_captures.items())
    return {name: capture(dispatcher, table) for name, capture in captures}


class EpochList(list[T]):
    """A list whose mutators call :func:`touch` on its owner; reads are a plain list's."""

    __slots__ = ("_owner",)

    def __init__(self, owner: object, iterable: Any = ()) -> None:
        super().__init__(iterable)
        self._owner = owner


class EpochDict(dict[K, V]):
    """A dict whose mutators call :func:`touch` on its owner; reads are a plain dict's."""

    __slots__ = ("_owner",)

    def __init__(self, owner: object, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._owner = owner


def _bumping(method: Callable[..., Any]) -> Callable[..., Any]:
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = method(self, *args, **kwargs)
        touch(self._owner)
        return result

    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


def _dict_setdefault(self: EpochDict[Any, Any], key: Any, default: Any = None) -> Any:
    if key in self:
        return self[key]
    result = dict.setdefault(self, key, default)
    touch(self._owner)
    return result


def _dict_pop(self: EpochDict[Any, Any], key: Any, *default: Any) -> Any:
    if default and key not in self:
        return default[0]  # no change: no bump, so a per-update pop(key, None) never recompiles
    result = dict.pop(self, key, *default)
    touch(self._owner)
    return result


# Set after the class body, so the types stay list's / dict's for mypy
for _cls, _names in (
    (
        EpochList,
        (
            "append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse",
            "__setitem__", "__delitem__", "__iadd__", "__imul__",
        ),
    ),
    (
        EpochDict,
        (
            "__setitem__", "__delitem__", "popitem", "clear", "update", "__ior__",
        ),
    ),
):  # fmt: skip
    for _name in _names:
        setattr(_cls, _name, _bumping(getattr(_cls.__mro__[1], _name)))
EpochDict.setdefault = _dict_setdefault  # type: ignore[method-assign,assignment]
EpochDict.pop = _dict_pop  # type: ignore[method-assign,assignment]


class SnapshotHolder:
    """
    The snapshot a Runner routes on (E-13 creates one per Runner).

    Compiles at creation. :attr:`current` is read once per update; :meth:`refresh` compiles a new
    snapshot and swaps the reference, so updates already running finish on the old one.
    """

    def __init__(self, dispatcher: Dispatcher) -> None:
        self.dispatcher = dispatcher
        self._warned: set[object] = set()
        self.current: DispatchTable
        self.refresh()

    def refresh(self) -> DispatchTable:
        """Compile the dispatcher's current graph and route on it from now on."""
        snapshot = self.dispatcher._compiled()
        with _lock:
            self.current = snapshot
            self._warned = set()
            _holders.add(self)
            raced = snapshot.epoch != _epoch
        if raced:
            # A mutation landed before this holder was registered, so it could not warn: compile
            # once more; any later mutation finds the holder registered and warns
            snapshot = self.current = self.dispatcher._compiled()
        return snapshot

    def close(self) -> None:
        """Stop warning about mutations (the Runner stopped)."""
        with _lock:
            _holders.discard(self)

    def _mutated(self, owner: object) -> None:
        if owner not in self.current.routers:
            return
        with _lock:
            if owner in self._warned:
                return
            self._warned.add(owner)
        level = 1
        frame: FrameType | None = sys._getframe(0)
        # Point at the first caller outside aiogram, whichever entry point mutated the graph
        while frame is not None and frame.f_code.co_filename.startswith(_PACKAGE):
            frame, level = frame.f_back, level + 1
        warnings.warn(
            f"{owner!r} was changed while a running routing snapshot uses it: "
            "the change applies after runner.refresh() or a restart",
            RuntimeWarning,
            stacklevel=level,
        )

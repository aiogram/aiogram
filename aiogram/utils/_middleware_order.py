"""
Middleware ordering shared by the request (session) and router middleware managers (D39).

Stdlib only: the session manager imports it, so it must not import the dispatcher.
"""

from __future__ import annotations

import inspect
import sys
from typing import Any, NamedTuple

#: A middleware to place next to: a class (its first registered instance) or a registered object
Anchor = object

_POSITIONAL = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)


class Entry(NamedTuple):
    middleware: Any
    """The registered object."""
    call: Any
    """What the chain runs: the middleware itself, or its 3.x adapter."""
    before: Anchor | None
    after: Anchor | None


def name(obj: Any) -> str:
    return getattr(obj, "__qualname__", None) or type(obj).__qualname__


def required_positional(middleware: Any) -> int | None:
    """
    How many positional arguments ``middleware`` requires.

    ``None`` when the signature is unknown or takes ``*args`` (a wrapper without
    ``functools.wraps``).
    """
    kwargs: dict[str, Any] = {}
    if sys.version_info >= (3, 14):
        import annotationlib  # noqa: PLC0415

        # Only the parameter kinds are read: never evaluate deferred annotations (PEP 649)
        kwargs["annotation_format"] = annotationlib.Format.FORWARDREF
    try:
        parameters = inspect.signature(middleware, **kwargs).parameters.values()
    except (TypeError, ValueError):
        return None
    if any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in parameters):
        return None
    return sum(p.kind in _POSITIONAL and p.default is p.empty for p in parameters)


def find(entries: list[Entry], anchor: Anchor, skip: int) -> int | None:
    for index, entry in enumerate(entries):
        if index == skip:
            continue
        if isinstance(anchor, type):
            if isinstance(entry.middleware, anchor):
                return index
        elif entry.middleware is anchor or (
            # each access to obj.method creates a new bound method: same function, same object
            inspect.ismethod(anchor) and entry.middleware == anchor
        ):
            return index
    return None


def resolve(
    entries: list[Entry], what: str = "request middleware", where: str = ""
) -> list[Entry]:
    """
    Registration order, moved by the anchors.

    Walks the entries in registration order and places each one after everything that must run
    outside it, so entries that no anchor relates keep their registration order.

    :param what: the noun the errors use (``"request middleware"``, ``"middleware"``)
    :param where: appended to the errors to name the manager (``" on <router>.message"``)
    """
    outer: list[list[int]] = [[] for _ in entries]
    for index, entry in enumerate(entries):
        for anchor, side in ((entry.before, "before"), (entry.after, "after")):
            if anchor is None:
                continue
            target = find(entries, anchor, index)
            if target is None:
                msg = (
                    f"{what} {name(entry.middleware)}{where} is anchored "
                    f"{side}={name(anchor)}, which is not registered"
                )
                raise ValueError(msg)
            if side == "before":
                outer[target].append(index)
            else:
                outer[index].append(target)

    order: list[int] = []
    placed: set[int] = set()
    stack: list[int] = []

    def place(index: int) -> None:
        if index in placed:
            return
        if index in stack:
            cycle = stack[stack.index(index) :][::-1]
            names = " -> ".join(name(entries[i].middleware) for i in [*cycle, cycle[0]])
            msg = f"{what} anchors{where} form a cycle: {names}"
            raise ValueError(msg)
        stack.append(index)
        for parent in sorted(outer[index]):
            place(parent)
        stack.pop()
        placed.add(index)
        order.append(index)

    for index in range(len(entries)):
        place(index)
    return [entries[index] for index in order]

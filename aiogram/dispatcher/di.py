"""
Parameter resolvers (D32): fill an ``Annotated[T, marker]`` parameter not by its name.

Kwargs DI stays the base mechanism (D31): a handler or filter parameter gets the ``data`` value
of the same name, and a ``**kwargs`` callable gets all of ``data``. A resolver registered in
:attr:`Dispatcher.param_resolvers <aiogram.dispatcher.dispatcher.Dispatcher.param_resolvers>`
claims parameters by their ``Annotated`` markers; every parameter no resolver claims keeps the
by-name lookup. The built-in ``Depends`` is a resolver built on this hook (G-02).

Protocol:

- :meth:`ParamResolver.claim` is called once per marker when the routing snapshot is compiled
  (not at registration: ``param_resolvers`` may still change before start). It returns a
  :class:`ResolvedParam` to claim the marker's parameter, or ``None``.
- :meth:`ResolvedParam.resolve` is awaited on the event loop for each call of the callable (also
  for a sync callable, before it moves to a thread) with the update's :class:`ResolveScope` and
  the ``data`` the callable is called with.

Rules:

- Resolvers are asked in ``param_resolvers`` order and the first claim of a marker wins.
  A parameter with two claimed markers raises :class:`TypeError` at compile, naming both
  resolvers.
- A claimed parameter gets the resolved value, even when ``data`` holds its name.
- A claimed positional-only parameter, or a claimed first positional parameter (it receives the
  event), raises :class:`TypeError` at compile.
- Only a top-level ``Annotated`` counts (``Annotated[T, m] | None`` is a plain union). With
  ``from __future__ import annotations`` names the module cannot resolve become
  :class:`typing.ForwardRef`, so ``Annotated[T, m]`` with a ``TYPE_CHECKING``-only ``T`` still
  finds ``m``; a marker that itself cannot be evaluated leaves the parameter to the by-name lookup.
- Resolvers apply to handlers, their filters, observer root filters and error handlers. Scene
  handlers and actions, startup / shutdown callbacks, filters nested in ``and_f`` / ``or_f`` /
  ``invert_f`` and middlewares use the by-name lookup only.
"""

from __future__ import annotations

import builtins
import functools
import inspect
import typing
from collections.abc import Awaitable, Iterable, Mapping
from typing import TYPE_CHECKING, Annotated, Any, Protocol

if TYPE_CHECKING:
    from .event.handler import CallableObject

__all__ = ("ParamResolver", "ResolveScope", "ResolvedParam")

SCOPE_KEY = "_aiogram_resolve_scope"
"""The ``data`` key of the update's :class:`ResolveScope`, set only when a snapshot has a claim."""

ResolutionPlan = tuple[tuple[str, "ResolvedParam"], ...]
"""``(parameter name, resolved parameter)`` pairs bound for one callable in one snapshot."""


class ResolveScope:
    """
    The per-update handle every resolution of one update shares.

    Opaque: no public attributes yet (G-02 adds the cache and the teardown stack). A resolver may
    key its own per-update state on it (weak references are supported).
    """

    __slots__ = ("__weakref__",)


class ResolvedParam(Protocol):
    """A claimed parameter, bound to its resolver."""

    def resolve(self, scope: ResolveScope, data: Mapping[str, Any]) -> Awaitable[Any]:
        """The value of the parameter for this call; ``data`` must not be changed."""


class ParamResolver(Protocol):
    """Claims ``Annotated`` parameters by their markers."""

    def claim(
        self, param: inspect.Parameter, annotation: Any, marker: Any
    ) -> ResolvedParam | None:
        """
        Claim ``param`` for ``marker``, one of its ``Annotated`` metadata items.

        ``annotation`` is ``T`` of ``Annotated[T, ...]`` and ``param.annotation`` the whole
        evaluated ``Annotated``. Return ``None`` to leave the marker to the next resolver.
        """


class AnnotatedParams:
    """
    Parameters of one callable that may carry ``Annotated`` markers (found at registration).

    The annotations are evaluated on the first compile with resolvers and cached here, so
    the per-path copies of a handler share one evaluation.
    """

    __slots__ = ("_evaluated", "callback", "params")

    def __init__(self, callback: Any, params: tuple[tuple[int, inspect.Parameter], ...]) -> None:
        self.callback = callback
        self.params = params
        """``(position in the signature, parameter)`` pairs."""
        self._evaluated: tuple[tuple[int, inspect.Parameter], ...] | None = None

    @property
    def evaluated(self) -> tuple[tuple[int, inspect.Parameter], ...]:
        """The parameters whose evaluated annotation is ``Annotated``, annotation replaced."""
        if self._evaluated is None:  # ponytail: two threads may both evaluate; same result
            namespace = _globals(self.callback)
            found = []
            for index, param in self.params:
                annotation = _evaluate(param.annotation, namespace)
                if typing.get_origin(annotation) is Annotated:
                    found.append((index, param.replace(annotation=annotation)))
            self._evaluated = tuple(found)
        return self._evaluated


def may_be_annotated(annotation: Any) -> bool:
    """True for an annotation that is, or may evaluate to, an ``Annotated`` form."""
    return (
        isinstance(annotation, str)
        or typing.get_origin(annotation) is Annotated
        or hasattr(annotation, "__value__")  # a PEP 695 alias or a 3.14 ForwardRef-like alias
    )


def _globals(callback: Any) -> dict[str, Any]:
    target = inspect.unwrap(callback)
    while isinstance(target, functools.partial):
        target = inspect.unwrap(target.func)
    target = getattr(target, "__func__", target)
    if not inspect.isfunction(target):
        target = getattr(type(target).__call__, "__func__", type(target).__call__)
    return getattr(target, "__globals__", {})


class _Namespace(dict[str, Any]):
    """``eval`` locals: names from the module, then builtins, else a :class:`typing.ForwardRef`."""

    def __init__(self, module: dict[str, Any]) -> None:
        super().__init__()
        self.module = module

    def __missing__(self, key: str) -> Any:
        if key in self.module:
            return self.module[key]
        if hasattr(builtins, key):
            return getattr(builtins, key)
        return typing.ForwardRef(key)


def _evaluate(annotation: Any, namespace: dict[str, Any]) -> Any:
    if isinstance(annotation, str):
        try:
            annotation = eval(annotation, namespace, _Namespace(namespace))  # noqa: S307
        except Exception:  # noqa: BLE001 - an unresolvable marker: the by-name lookup
            return None
    if typing.get_origin(annotation) is not Annotated:
        value = getattr(annotation, "__value__", None)  # PEP 695 `type X = Annotated[...]`
        if typing.get_origin(value) is Annotated:
            return value
    return annotation


def _name(obj: Any) -> str:
    return getattr(obj, "__qualname__", None) or type(obj).__qualname__


def bind(callable_: CallableObject, resolvers: Iterable[ParamResolver]) -> ResolutionPlan:
    """
    The resolution plan of ``callable_`` under ``resolvers``; ``()`` when nothing is claimed.

    Raises :class:`TypeError` for a configuration error, naming the callable and the parameter.
    """
    annotated = callable_.annotated
    resolvers = tuple(resolvers)
    if annotated is None or not resolvers:
        return ()
    plan: list[tuple[str, ResolvedParam]] = []
    for index, param in annotated.evaluated:
        claims = []
        for marker in param.annotation.__metadata__:
            for resolver in resolvers:
                resolved = resolver.claim(param, param.annotation.__origin__, marker)
                if resolved is not None:
                    claims.append((resolver, resolved))
                    break
        if not claims:
            continue
        where = f"parameter {param.name!r} of {_name(callable_.callback)}"
        if len(claims) > 1:
            names = " and ".join(repr(resolver) for resolver, _ in claims)
            msg = f"{where} has markers claimed by two resolvers: {names}"
            raise TypeError(msg)
        if param.kind is inspect.Parameter.POSITIONAL_ONLY:
            msg = f"{where} is claimed by {claims[0][0]!r} but positional-only"
            raise TypeError(msg)
        if index == 0 and param.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD:
            msg = f"{where} is claimed by {claims[0][0]!r} but receives the event"
            raise TypeError(msg)
        plan.append((param.name, claims[0][1]))
    return tuple(plan)


class Binder:
    """Binds callables to one snapshot's resolvers and records whether anything was claimed."""

    __slots__ = ("claimed", "resolvers")

    def __init__(self, resolvers: Iterable[ParamResolver]) -> None:
        self.resolvers = tuple(resolvers)
        self.claimed = False

    def bind(self, callable_: CallableObject) -> ResolutionPlan:
        plan = bind(callable_, self.resolvers)
        if plan:
            self.claimed = True
        return plan


async def resolve(plan: ResolutionPlan, data: Mapping[str, Any]) -> dict[str, Any]:
    """The values of ``plan``'s parameters for one call."""
    scope = data.get(SCOPE_KEY)
    if scope is None:  # outside feed_update (a direct propagate_event): a scope for this call
        scope = ResolveScope()
    return {name: await resolved.resolve(scope, data) for name, resolved in plan}

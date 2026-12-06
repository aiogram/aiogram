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
  A parameter with two claimed markers raises :class:`TypeError` at compile, naming both.
- A claimed parameter gets the resolved value, even when ``data`` holds its name.
- A claimed positional-only parameter, or a claimed first positional parameter (it receives the
  event), raises :class:`TypeError` at compile.
- Only a top-level ``Annotated`` counts (``Annotated[T, m] | None`` is a plain union); a direct,
  non-generic PEP 695 alias of an ``Annotated`` form counts (an alias of an alias or a
  subscripted generic alias does not). String annotations (``from __future__ import
  annotations``) are evaluated in the module of the callable: a ``T`` that does not resolve there
  (a ``TYPE_CHECKING``-only import) becomes a :class:`typing.ForwardRef` and the markers are still
  found; a marker that does not evaluate there (a name local to a function) leaves the parameter
  to the by-name lookup.
- Resolvers apply to handlers, their filters, observer root filters and error handlers. Error
  handlers are routed by ``propagate_event``, which compiles on every error from the dispatcher's
  current configuration, as the rest of the error path does. Scene handlers and actions,
  startup / shutdown callbacks, filters nested in ``and_f`` / ``or_f`` / ``invert_f`` and
  middlewares use the by-name lookup only.
"""

from __future__ import annotations

import ast
import functools
import inspect
import sys
import typing
from collections.abc import Awaitable, Iterable, Mapping
from typing import TYPE_CHECKING, Annotated, Any, Protocol

import typing_extensions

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


_ALIAS_TYPES: tuple[type, ...] = tuple(
    {
        typing_extensions.TypeAliasType,
        getattr(typing, "TypeAliasType", typing_extensions.TypeAliasType),
    }
)
"""PEP 695 alias classes (``type X = ...``); their ``__value__`` is lazy and may raise."""


def may_be_annotated(annotation: Any) -> bool:
    """True if ``annotation`` is, or may evaluate to, ``Annotated`` (nothing is evaluated)."""
    return isinstance(annotation, (str, typing.ForwardRef, *_ALIAS_TYPES)) or (
        typing.get_origin(annotation) is Annotated
    )


def _globals(callback: Any) -> dict[str, Any]:
    """The module namespace string annotations of ``callback`` are evaluated in."""
    target = inspect.unwrap(callback)
    while isinstance(target, functools.partial):
        target = inspect.unwrap(target.func)
    target = getattr(target, "__func__", target)
    if not inspect.isfunction(target):
        # A class (its __init__ signature) or a callable object (its __call__): the function
        # that defines the signature, which a base class in another module may provide
        defining = target.__init__ if inspect.isclass(target) else type(target).__call__
        if inspect.isfunction(defining):
            target = defining
    namespace = getattr(target, "__globals__", None)
    if namespace is not None:
        return namespace  # type: ignore[no-any-return]
    module = sys.modules.get(getattr(target, "__module__", None) or "")
    return vars(module) if module is not None else {}


def _eval_node(node: ast.expr, namespace: dict[str, Any]) -> Any:
    # A separate locals mapping: an assignment expression must not write into the module
    code = compile(ast.Expression(node), "<annotation>", "eval")
    return eval(code, namespace, {})  # noqa: S307


def _evaluate_source(source: str, namespace: dict[str, Any]) -> Any:
    """
    A string annotation's value; ``None`` when it cannot be evaluated.

    For ``Annotated[T, *markers]`` only ``Annotated`` and the markers must evaluate: an
    unresolvable ``T`` (a ``TYPE_CHECKING``-only import) becomes a :class:`typing.ForwardRef`.
    """
    try:
        return _eval_node(ast.parse(source.strip(), mode="eval").body, namespace)
    except Exception:  # noqa: BLE001 - retried part by part below
        pass
    try:
        node = ast.parse(source.strip(), mode="eval").body
    except SyntaxError:
        return None
    if not (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Tuple)
        and len(node.slice.elts) >= 2  # noqa: PLR2004 - a type and a marker
    ):
        return None
    type_node, *marker_nodes = node.slice.elts
    try:
        if _eval_node(node.value, namespace) is not Annotated:
            return None
        markers = tuple(_eval_node(marker, namespace) for marker in marker_nodes)
    except Exception:  # noqa: BLE001 - an unresolvable marker: the by-name lookup
        return None
    try:
        type_ = _eval_node(type_node, namespace)
    except Exception:  # noqa: BLE001
        type_ = typing.ForwardRef(ast.unparse(type_node))
    try:
        return Annotated[(type_, *markers)]
    except Exception:  # noqa: BLE001 - not a valid Annotated form after all
        return None


def _evaluate(annotation: Any, namespace: dict[str, Any]) -> Any:
    """The ``Annotated`` form ``annotation`` stands for, else ``None``."""
    for _ in range(3):  # a quoted annotation under postponed evaluation is a string in a string
        if isinstance(annotation, typing.ForwardRef):
            annotation = annotation.__forward_arg__
        if not isinstance(annotation, str):
            break
        annotation = _evaluate_source(annotation, namespace)
    if isinstance(annotation, _ALIAS_TYPES):
        try:
            annotation = annotation.__value__  # type: ignore[attr-defined,unused-ignore]
        except Exception:  # noqa: BLE001 - a lazy alias value that cannot be evaluated
            return None
    return annotation if typing.get_origin(annotation) is Annotated else None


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
            if isinstance(marker, typing.ForwardRef):  # 3.14+: a marker that did not evaluate
                continue
            for resolver in resolvers:
                resolved = resolver.claim(param, param.annotation.__origin__, marker)
                if resolved is not None:
                    claims.append((resolver, resolved, marker))
                    break
        if not claims:
            continue
        where = f"parameter {param.name!r} of {_name(callable_.callback)}"
        if len(claims) > 1:
            names = " and ".join(f"{marker!r} by {resolver!r}" for resolver, _, marker in claims)
            msg = f"{where} has more than one claimed marker: {names}"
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

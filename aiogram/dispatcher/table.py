"""
Compiled routing table and its executor (internal).

:func:`compile_table` turns a dispatcher's router tree into an immutable :class:`DispatchTable`;
:func:`execute` runs one update through it. The middleware chains are built at compile (a tuple per
chain, anchors resolved, E-06), so running a compiled table creates one
:class:`~aiogram.dispatcher.middlewares.base.MiddlewareContext` per chain run and no
``functools.partial`` chain or closure per router. The table is the routing snapshot (D114); its
lifecycle (epoch cache, holders) is in :mod:`aiogram.dispatcher.snapshot`.

Semantics are 3.x's (03 §3, R09), with one documented break (D111 / PD-19, breaking change 24): a
router's outer middlewares for an event type run only when a router at or below it has a handler
for that type. Data scopes, each a shallow copy of the one above it, as in 3.x:

- update scope: the dict the ``dp.update`` outer chain gets;
- router scope: a copy at router entry, ``event_router`` set there; outer middlewares get it;
- body scope: a copy past the outer chain; root-filter results are merged into it;
- trigger scope: a copy shared by the candidates of one router (``handler`` set per candidate);
  inner middlewares get it, so their writes survive a ``SkipHandler``;
- candidate scope: copied lazily at the first dict-returning filter and merged into the trigger
  scope only when every filter passes, so a failed candidate leaves nothing behind.

The table captures the graph's structure when it is compiled: mutating routers while an update
runs is not supported and does not affect that update.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from aiogram import loggers
from aiogram.filters.execution import SyncFilterMode
from aiogram.types.update import UpdateTypeLookupError

from . import snapshot
from .di import SCOPE_KEY, Binder, ResolveScope
from .event.bases import UNHANDLED, SkipHandler
from .middlewares.base import MiddlewareContext

if TYPE_CHECKING:
    from aiogram.client.bot import Bot
    from aiogram.filters.command import CommandObject
    from aiogram.types import TelegramObject, Update

    from .dispatcher import Dispatcher
    from .event.handler import FilterObject, HandlerObject
    from .middlewares.manager import MiddlewareCall
    from .router import Router

__all__ = (
    "Candidate",
    "DispatchTable",
    "EventPlan",
    "HandlerResultHook",
    "RouterFrame",
    "RoutingKeys",
    "Step",
    "check_graph",
    "check_middlewares",
    "compile_filter",
    "compile_plan",
    "compile_table",
    "enter_frame",
    "execute",
    "route_update",
    "routing_keys",
)

Chain = Callable[[Any, dict[str, Any]], Any]
HandlerResultHook = Callable[[Any, dict[str, Any]], Any]
"""``(value, data) -> value``: sees each handler's return value inside its middleware scope."""


@dataclass(frozen=True, slots=True)
class Step:
    """A filter with its execution kind chosen for one snapshot (D34)."""

    filter: FilterObject
    run: Chain
    """``(event, data) -> result``: awaits or calls the filter, on the loop or in a thread."""


async def _run_inline(filter_: FilterObject, event: Any, data: dict[str, Any]) -> Any:
    return filter_.call_inline(event, data)


def compile_filter(
    filter_: FilterObject, sync_filters: SyncFilterMode, *, binder: Binder | None = None
) -> Step:
    """
    Choose how ``filter_`` runs under ``sync_filters``.

    Async filters are awaited. A sync filter marked by ``inline()`` / ``blocking()`` keeps its
    marker; the others follow ``sync_filters``. With ``binder``, parameters its resolvers claim
    are resolved on the loop before the filter runs (G-01).
    """
    plan = binder.bind(filter_) if binder is not None else ()
    if filter_.awaitable:
        return Step(
            filter_, functools.partial(filter_.call_resolved, plan) if plan else filter_.call_event
        )
    mode = filter_.mode or sync_filters
    if mode is SyncFilterMode.INLINE:
        if plan:
            return Step(filter_, functools.partial(filter_.call_inline_resolved, plan))
        return Step(filter_, functools.partial(_run_inline, filter_))
    # FilterObject.call_event hops to a thread for a sync callable
    return Step(
        filter_, functools.partial(filter_.call_resolved, plan) if plan else filter_.call_event
    )


@dataclass(frozen=True, slots=True)
class Candidate:
    router: Router
    handler: HandlerObject
    """``data["handler"]``: a copy of the registered handler, flags merged along this path."""
    filters: tuple[Step, ...]
    call: Chain
    """The inner chain (inherited inner middlewares root first, then the handler's own) ending in
    the handler."""


@dataclass(frozen=True, slots=True)
class RouterFrame:
    router: Router
    parent: RouterFrame | None
    root_filters: tuple[Step, ...]
    candidates: tuple[Candidate, ...]
    span: range
    """Positions of :attr:`candidates` in :attr:`EventPlan.candidates`."""
    # Set right after the frame is created (they refer back to it); never changed afterwards.
    children: tuple[RouterFrame, ...] = ()
    outer: Chain = None  # type: ignore[assignment]
    """The router's outer chain for this event type, ending in the frame body."""


@dataclass(frozen=True, slots=True)
class EventPlan:
    event_type: str
    frames: tuple[RouterFrame, ...]
    """DFS order (3.x ``sub_routers`` order); ``frames[0]`` is the root."""
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True, slots=True)
class DispatchTable:
    dispatcher: Dispatcher
    update: RouterFrame
    """The ``dp.update`` level: the routing stage, then the user's ``dp.update`` handlers."""
    by_event: Mapping[str, EventPlan]
    """Only event types with at least one handler in the tree."""
    workflow_data: Mapping[str, Any]
    epoch: int
    """The topology epoch read before the graph was walked (:mod:`aiogram.dispatcher.snapshot`)."""
    routers: frozenset[Router]
    """Every router of the graph, handlers or not (a mutation of one makes this snapshot stale)."""
    tracers: tuple[Any, ...]
    """``dp.tracers`` at compile (H-06)."""
    param_resolvers: tuple[Any, ...]
    """``dp.param_resolvers`` at compile (G-01)."""
    dependency_overrides: Mapping[Any, Any]
    """``dp.dependency_overrides`` at compile (G-02)."""
    captures: Mapping[str, Any]
    """Results of :func:`~aiogram.dispatcher.snapshot.register_snapshot_capture` hooks by name."""
    resolves: bool = False
    """A resolver claimed a parameter: :func:`execute` gives each update a ``ResolveScope``."""

    @property
    def outer_chain(self) -> Chain:
        """The prebuilt ``dp.update`` outer chain."""
        return self.update.outer


# ------------------------------------------------------------------------------------------------
# Routing keys (a Python shim until E-09 swaps in the native ``update.routing_keys()``)
# ------------------------------------------------------------------------------------------------

# The order of the if-chain in Update.event_type: it decides when an update has two event fields
_EVENT_FIELDS: Final[tuple[str, ...]] = (
    "message",
    "edited_message",
    "channel_post",
    "edited_channel_post",
    "inline_query",
    "chosen_inline_result",
    "callback_query",
    "shipping_query",
    "pre_checkout_query",
    "poll",
    "poll_answer",
    "my_chat_member",
    "chat_member",
    "chat_join_request",
    "message_reaction",
    "message_reaction_count",
    "chat_boost",
    "removed_chat_boost",
    "deleted_business_messages",
    "business_connection",
    "edited_business_message",
    "business_message",
    "purchased_paid_media",
    "guest_message",
    "managed_bot",
    "subscription",
    "stopped_message_generation",
    "widget_query",
    "shared_widget_query",
)
_EVENT_PRIORITY: Final[dict[str, int]] = {name: i for i, name in enumerate(_EVENT_FIELDS)}


class RoutingKeys:
    """
    What routing reads from one update.

    ``event_type`` and ``event`` are computed at once; the other keys on first access.
    """

    def __init__(self, update: Update) -> None:
        # The fields set on the update (usually update_id and one event), not all 30 fields
        found = [
            name
            for name in update.model_fields_set
            if name in _EVENT_PRIORITY and getattr(update, name) is not None
        ]
        if not found:
            msg = "Update does not contain any known event type."
            raise UpdateTypeLookupError(msg)
        self.event_type: str = min(found, key=_EVENT_PRIORITY.__getitem__)
        self.event: TelegramObject = getattr(update, self.event_type)

    @functools.cached_property
    def text(self) -> str | None:
        """``text`` or ``caption``, as :class:`~aiogram.filters.command.Command` reads them."""
        from aiogram.types import Message  # noqa: PLC0415

        if not isinstance(self.event, Message):
            return None
        return self.event.text or self.event.caption

    @functools.cached_property
    def command(self) -> CommandObject | None:
        """The command, parsed by the exact 3.x rule (``Command.extract_command``)."""
        from aiogram.filters.command import Command, CommandException  # noqa: PLC0415

        if not self.text:
            return None
        try:
            return Command.extract_command(self.text)
        except CommandException:
            return None

    @functools.cached_property
    def callback_data(self) -> str | None:
        from aiogram.types import CallbackQuery  # noqa: PLC0415

        return self.event.data if isinstance(self.event, CallbackQuery) else None

    @functools.cached_property
    def chat_type(self) -> str | None:
        chat = getattr(self.event, "chat", None)
        return getattr(chat, "type", None)

    @functools.cached_property
    def content_kind(self) -> str | None:
        from aiogram.types import Message  # noqa: PLC0415

        return self.event.content_type if isinstance(self.event, Message) else None


def routing_keys(update: Update) -> RoutingKeys:
    """Routing keys of an update; raises :class:`UpdateTypeLookupError` for an unknown type."""
    return RoutingKeys(update)


# ------------------------------------------------------------------------------------------------
# Compile
# ------------------------------------------------------------------------------------------------


def _run_chain(
    chain: tuple[MiddlewareCall, ...], terminal: Chain, event: Any, data: dict[str, Any]
) -> Any:
    # Not async: returns next()'s coroutine, one frame less per chain run
    return MiddlewareContext(event, data, terminal, chain).next()


def _chain(middlewares: Iterable[MiddlewareCall], terminal: Chain) -> Chain:
    """``terminal`` behind ``middlewares``: one context per run over a prebuilt tuple."""
    chain = tuple(middlewares)
    if not chain:
        return terminal
    return functools.partial(_run_chain, chain, terminal)


def _inner_middlewares(path: tuple[Router, ...], event_type: str) -> list[MiddlewareCall]:
    """Inner middlewares a handler at the end of ``path`` (root first) inherits, root first."""
    middlewares: list[MiddlewareCall] = []
    for item in path:
        observer = item.observers.get(event_type)
        if observer:
            middlewares.extend(observer.middleware.chain)
    return middlewares


def _path_handler(handler: HandlerObject, path: tuple[Router, ...]) -> HandlerObject:
    """
    ``handler`` with the flags of ``path`` merged under its own (D57): the nearest value wins.

    A shallow copy: the registered object is never changed, and a copy skips ``__post_init__``.
    """
    flags: dict[str, Any] = {}
    for router in path:
        flags.update(router.flags)
    flags.update(handler.flags)
    view = copy.copy(handler)
    view.flags = flags
    return view


def _path_text(path: tuple[Router, ...]) -> str:
    return " > ".join(router.name for router in path)


def check_graph(root: Router) -> None:
    """
    Raise when a router is reachable from ``root`` through two paths (a diamond, D56 / D90).

    Its handlers would be tried twice for one update. A router may still be included in several
    dispatchers or trees.
    """
    seen: dict[Router, tuple[Router, ...]] = {}

    def walk(router: Router, path: tuple[Router, ...]) -> None:
        path = (*path, router)
        first = seen.setdefault(router, path)
        if first is not path:
            msg = (
                f"{router!r} is reachable through two paths in {root!r}: "
                f"{_path_text(first)} and {_path_text(path)}. "
                "A router may be included only once in one dispatcher"
            )
            raise RuntimeError(msg)
        for sub in router.sub_routers:
            walk(sub, path)

    walk(root, ())


def check_middlewares(root: Router) -> None:
    """Resolve the middleware anchors of every observer under ``root``, as compiling would."""
    for router in root.chain_tail:
        for observer in router.observers.values():
            observer.outer_middleware.chain  # noqa: B018 - resolving is the check
            observer.middleware.chain  # noqa: B018


def _terminal(
    handler: HandlerObject, hook: HandlerResultHook | None, binder: Binder | None = None
) -> Chain:
    plan = binder.bind(handler) if binder is not None else ()
    call = functools.partial(handler.call_resolved, plan) if plan else handler.call_event
    if hook is None:
        return call
    return functools.partial(_call_hooked, call, hook)


async def _call_hooked(
    call: Chain, hook: HandlerResultHook, event: Any, data: dict[str, Any]
) -> Any:
    return hook(await call(event, data), data)


def _frame(
    path: tuple[Router, ...],
    event_type: str,
    parent: RouterFrame | None,
    candidates: list[Candidate],
    terminals: Callable[[HandlerObject], Chain],
    sync_filters: SyncFilterMode,
    binder: Binder | None = None,
) -> RouterFrame:
    """The frame of ``path[-1]`` (``path`` is root first); its candidates go to ``candidates``."""
    router = path[-1]
    observer = router.observers.get(event_type)
    start = len(candidates)
    if observer is not None:
        inner = _inner_middlewares(path, event_type)
        for registered in observer.handlers:
            handler = _path_handler(registered, path)
            candidates.append(
                Candidate(
                    router=router,
                    handler=handler,
                    filters=tuple(
                        compile_filter(f, sync_filters, binder=binder)
                        for f in handler.filters or ()
                    ),
                    call=_chain((*inner, *handler.middlewares), terminals(handler)),
                )
            )
    frame = RouterFrame(
        router=router,
        parent=parent,
        root_filters=tuple(
            compile_filter(f, sync_filters, binder=binder)
            for f in (observer._handler.filters or ())
        )
        if observer is not None
        else (),
        candidates=tuple(candidates[start:]),
        span=range(start, len(candidates)),
    )
    body = functools.partial(_frame_body, frame)
    outer = observer.outer_middleware.chain if observer is not None else ()
    # The outer chain's terminal copies the data, as 3.x does; without outer middlewares no
    # one else holds the router scope, so the copy is skipped
    object.__setattr__(  # noqa: PLC2801 - frozen dataclass, set once while compiling
        frame, "outer", _chain(outer, functools.partial(_copy_into, body)) if outer else body
    )
    return frame


def compile_plan(
    root: Router,
    event_type: str,
    *,
    on_handler_result: HandlerResultHook | None = None,
    sync_filters: SyncFilterMode = SyncFilterMode.INLINE,
    binder: Binder | None = None,
) -> EventPlan | None:
    """
    The plan of one event type over ``root``'s subtree, or ``None`` when it has no handler.

    A router gets a frame iff its subtree has a handler for ``event_type`` (D111 / PD-19).
    Inherited inner middlewares and flags follow the path from ``root``'s own parents (its
    :attr:`~aiogram.dispatcher.router.Router.chain_head`) down to each router.
    ``binder`` binds the handlers and filters to parameter resolvers (G-01).
    """
    prefix = tuple(reversed(tuple(root.chain_head)))[:-1]
    candidates: list[Candidate] = []
    frames: list[RouterFrame] = []

    def terminals(handler: HandlerObject) -> Chain:
        return _terminal(handler, on_handler_result, binder)

    def build(path: tuple[Router, ...], parent: RouterFrame | None) -> RouterFrame | None:
        mark = len(candidates), len(frames)
        frame = _frame(path, event_type, parent, candidates, terminals, sync_filters, binder)
        frames.append(frame)
        children = tuple(
            child
            for child in (build((*path, sub), frame) for sub in path[-1].sub_routers)
            if child is not None
        )
        if not frame.candidates and not children:
            del candidates[mark[0] :], frames[mark[1] :]
            return None
        object.__setattr__(frame, "children", children)  # noqa: PLC2801 - see _frame
        return frame

    if build((*prefix, root), None) is None:
        return None
    return EventPlan(event_type=event_type, frames=tuple(frames), candidates=tuple(candidates))


def compile_table(
    dispatcher: Dispatcher, *, on_handler_result: HandlerResultHook | None = None
) -> DispatchTable:
    """
    Compile ``dispatcher``'s router tree.

    ``on_handler_result(value, data) -> value`` is called with each handler's return value,
    inside the handler's inner and outer middlewares (not for ``SkipHandler`` or an error).
    Raises :class:`RuntimeError` on a diamond (:func:`check_graph`) and :class:`TypeError` on a
    parameter resolver configuration error (:mod:`aiogram.dispatcher.di`).
    The execution kind of each sync filter comes from ``dispatcher.sync_filters`` (D34), so a
    router shared by two dispatchers runs per dispatcher.
    """
    # Read before the graph: a mutation that races the walk then leaves this snapshot stale
    epoch = snapshot.epoch()
    check_graph(dispatcher)
    routers = frozenset(dispatcher.chain_tail)
    param_resolvers = tuple(dispatcher.param_resolvers)
    binder = Binder(param_resolvers) if param_resolvers else None
    event_types = {
        name
        for router in routers
        for name, observer in router.observers.items()
        if observer.handlers and name != "update"
    }
    by_event: dict[str, EventPlan] = {}
    for event_type in sorted(event_types):
        plan = compile_plan(
            dispatcher,
            event_type,
            on_handler_result=on_handler_result,
            sync_filters=dispatcher.sync_filters,
            binder=binder,
        )
        if plan is not None:  # pragma: no branch - event_types only holds types with a handler
            by_event[event_type] = plan
    from .dispatcher import Dispatcher  # noqa: PLC0415 - dispatcher imports this module

    builtin_listener = Dispatcher._listen_update
    plans = MappingProxyType(by_event)
    routing_stage = functools.partial(route_update, plans)

    def terminals(handler: HandlerObject) -> Chain:
        # The built-in listener only: a subclass override of _listen_update still runs as written
        callback = handler.callback
        if (
            getattr(callback, "__func__", None) is builtin_listener
            and getattr(callback, "__self__", None) is dispatcher
        ):
            return routing_stage
        return _terminal(handler, on_handler_result, binder)

    update = _frame((dispatcher,), "update", None, [], terminals, dispatcher.sync_filters, binder)
    table = DispatchTable(
        dispatcher=dispatcher,
        update=update,
        by_event=plans,
        workflow_data=MappingProxyType(dict(dispatcher.workflow_data)),
        epoch=epoch,
        routers=routers,
        tracers=tuple(dispatcher.tracers),
        param_resolvers=param_resolvers,
        dependency_overrides=MappingProxyType(dict(dispatcher.dependency_overrides)),
        captures=MappingProxyType({}),
        resolves=binder is not None and binder.claimed,
    )
    captures = snapshot._run_captures(dispatcher, table)
    if not captures:
        return table
    return dataclasses.replace(table, captures=MappingProxyType(captures))


# ------------------------------------------------------------------------------------------------
# Execute (stage boundaries are separate functions for the tracing / error plans to wrap)
# ------------------------------------------------------------------------------------------------


async def execute(table: DispatchTable, bot: Bot, update: Update, data: dict[str, Any]) -> Any:
    """Run one update through ``table``; ``data`` holds the caller's extra keyword arguments."""
    scope = {"dispatcher": table.dispatcher, **table.workflow_data, **data, "bot": bot}
    if table.resolves:
        scope[SCOPE_KEY] = ResolveScope()
    return await table.outer_chain(update, scope)


async def route_update(
    plans: Mapping[str, EventPlan], update: Update, data: dict[str, Any]
) -> Any:
    """The routing stage: the first ``dp.update`` handler (3.x ``Dispatcher._listen_update``)."""
    try:
        keys = routing_keys(update)
    except UpdateTypeLookupError as e:
        # Constant text: Python keeps every distinct warning text for the process lifetime
        warnings.warn(
            "Detected unknown update type.\n"
            "Seems like Telegram Bot API was updated and you have "
            "installed not latest version of aiogram framework",
            RuntimeWarning,
            stacklevel=2,
        )
        loggers.event.debug("Unknown update type: %r", update)
        raise SkipHandler() from e
    plan = plans.get(keys.event_type)
    if plan is None:
        return UNHANDLED
    return await enter_frame(plan.frames[0], keys.event, {**data, "event_update": update})


async def enter_frame(frame: RouterFrame, event: Any, data: dict[str, Any]) -> Any:
    """Enter a router: ``data`` is its router scope, a dict the caller hands over."""
    data["event_router"] = frame.router
    return await frame.outer(event, data)


async def _copy_into(body: Chain, event: Any, data: dict[str, Any]) -> Any:
    return await body(event, {**data})


async def _frame_body(frame: RouterFrame, event: Any, data: dict[str, Any]) -> Any:
    """Root filters, own candidates, then the children; ``data`` is the body scope."""
    if frame.root_filters:
        scope = await check_filters(frame.root_filters, event, data)
        if scope is None:
            return UNHANDLED
        if scope is not data:
            data.update(scope)
    if frame.candidates:
        response = await trigger(frame.candidates, event, data)
        if response is not UNHANDLED:
            return response
    for child in frame.children:
        response = await enter_frame(child, event, {**data})
        if response is not UNHANDLED:
            return response
    return UNHANDLED


def _warn_overwrite(filter_: FilterObject, result: dict[str, Any], scope: dict[str, Any]) -> None:
    """D36: a filter's dict result replaces an existing key (later wins); warn once per key."""
    for key in result.keys() & scope.keys():
        if key not in filter_.warned_keys:
            filter_.warned_keys.add(key)
            warnings.warn(
                f"Filter {filter_.magic or filter_.callback!r} overwrote the data key {key!r}",
                RuntimeWarning,
                stacklevel=2,
            )


async def check_filters(
    filters: tuple[Step, ...], event: Any, data: dict[str, Any]
) -> dict[str, Any] | None:
    """
    ``None`` if a filter fails, else the scope the filters produced.

    That is ``data`` itself when no filter returned a dict, else a copy with the results merged;
    ``data`` is never changed.
    """
    scope = data
    for step in filters:
        result = await step.run(event, scope)
        if not result:
            return None
        if isinstance(result, dict):
            _warn_overwrite(step.filter, result, scope)
            if scope is data:
                scope = {**data}
            scope.update(result)
    return scope


async def trigger(candidates: tuple[Candidate, ...], event: Any, data: dict[str, Any]) -> Any:
    """The first candidate whose filters pass and that does not raise ``SkipHandler`` wins."""
    scope = {**data}
    for candidate in candidates:
        scope["handler"] = candidate.handler
        if candidate.filters:
            checked = await check_filters(candidate.filters, event, scope)
            if checked is None:
                continue
            if checked is not scope:
                scope.update(checked)
        try:
            return await candidate.call(event, scope)
        except SkipHandler:
            continue
    return UNHANDLED

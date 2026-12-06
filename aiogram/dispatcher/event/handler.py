import asyncio
import inspect
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from magic_filter.magic import MagicFilter as OriginalMagicFilter

from aiogram.dispatcher.di import AnnotatedParams, ResolutionPlan, may_be_annotated, resolve
from aiogram.dispatcher.flags import extract_flags_from_object
from aiogram.filters.base import Filter
from aiogram.filters.execution import SyncFilterMode, _Marked

CallbackType = Callable[..., Any]

_PLAIN_RESULTS = (bool, dict, type(None))
"""Filter result types that are never awaitable: checked without ``inspect.isawaitable`` (D122)."""

_ACCEPTED_PARAM_KINDS = {
    inspect.Parameter.POSITIONAL_ONLY,
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
    inspect.Parameter.KEYWORD_ONLY,
}


@dataclass
class CallableObject:
    callback: CallbackType
    awaitable: bool = field(init=False)
    params: set[str] = field(init=False)
    varkw: bool = field(init=False)
    annotated: AnnotatedParams | None = field(init=False, repr=False, compare=False)
    """Parameters that may carry ``Annotated`` markers (G-01); ``None`` when there are none."""

    def __post_init__(self) -> None:
        callback = inspect.unwrap(self.callback)
        self.awaitable = (
            inspect.isawaitable(callback)
            or inspect.iscoroutinefunction(callback)
            # A callable object is async when its `__call__` is a coroutine function
            or (callable(callback) and inspect.iscoroutinefunction(type(callback).__call__))
        )

        kwargs: dict[str, Any] = {}
        if sys.version_info >= (3, 14):
            import annotationlib

            kwargs["annotation_format"] = annotationlib.Format.FORWARDREF

        try:
            signature = inspect.signature(callback, **kwargs)
        except (ValueError, TypeError):  # pragma: no cover
            self.params = set()
            self.varkw = False
            self.annotated = None
            return

        params: set[str] = set()
        varkw: bool = False
        annotated: list[tuple[int, inspect.Parameter]] = []

        for index, p in enumerate(signature.parameters.values()):
            if p.kind in _ACCEPTED_PARAM_KINDS:
                params.add(p.name)
                if may_be_annotated(p.annotation):
                    annotated.append((index, p))
            elif p.kind == inspect.Parameter.VAR_KEYWORD:
                varkw = True
        self.params = params
        self.varkw = varkw
        # Evaluated only when a snapshot with resolvers is compiled (aiogram.dispatcher.di)
        self.annotated = AnnotatedParams(callback, tuple(annotated)) if annotated else None

    def _prepare_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        if self.varkw:
            return kwargs

        return {k: kwargs[k] for k in self.params if k in kwargs}

    async def call(self, *args: Any, **kwargs: Any) -> Any:
        wrapped = partial(self.callback, *args, **self._prepare_kwargs(kwargs))
        if self.awaitable:
            return await wrapped()
        return await asyncio.to_thread(wrapped)

    async def call_event(self, event: Any, data: dict[str, Any]) -> Any:
        """
        ``call(event, **data)`` without copying ``data`` first (the dispatch executor's path).

        The callback still gets its own keyword arguments, so it cannot change ``data``.
        """
        kwargs = self._prepare_kwargs(data)
        if self.awaitable:
            return await self.callback(event, **kwargs)
        return await asyncio.to_thread(partial(self.callback, event, **kwargs))

    async def resolve_kwargs(self, plan: ResolutionPlan, data: dict[str, Any]) -> dict[str, Any]:
        """The by-name keyword arguments with ``plan``'s resolved values over them (G-01)."""
        return {**self._prepare_kwargs(data), **await resolve(plan, data)}

    async def call_resolved(self, plan: ResolutionPlan, event: Any, data: dict[str, Any]) -> Any:
        """:meth:`call_event` with ``plan``'s parameters resolved (on the loop, also for sync)."""
        kwargs = await self.resolve_kwargs(plan, data)
        if self.awaitable:
            return await self.callback(event, **kwargs)
        return await asyncio.to_thread(partial(self.callback, event, **kwargs))


@dataclass
class FilterObject(CallableObject):
    magic: OriginalMagicFilter | None = None
    mode: SyncFilterMode | None = None
    """Set by ``inline()`` / ``blocking()``: where this sync filter runs."""
    warned_keys: set[str] = field(default_factory=set, init=False, repr=False)
    """Data keys this filter's result already overwrote (D36 warns once per key)."""

    def __post_init__(self) -> None:
        if isinstance(self.callback, _Marked):
            self.mode = self.callback.mode
            self.callback = self.callback.fn
        if isinstance(self.callback, OriginalMagicFilter):
            # MagicFilter instance is callable but generates
            # only "CallOperation" instead of applying the filter
            self.magic = self.callback
            self.callback = self.callback.resolve

        super().__post_init__()

        if self.magic is not None:
            # ``resolve(value)`` takes the event only, in every mode: no data keyword reaches it
            self.params = set()
            self.varkw = False
            self.annotated = None

        if self.mode is not None:
            # The marker was checked to be sync (a Filter instance is "awaitable" by __await__)
            self.awaitable = False
        elif isinstance(self.callback, Filter):
            self.awaitable = True

    async def call(self, *args: Any, **kwargs: Any) -> Any:
        if self.mode is SyncFilterMode.INLINE:
            return self._checked(self.callback(*args, **self._prepare_kwargs(kwargs)))
        return self._checked(await super().call(*args, **kwargs))

    async def call_event(self, event: Any, data: dict[str, Any]) -> Any:
        return self._checked(await super().call_event(event, data))

    def call_inline(self, event: Any, data: dict[str, Any]) -> Any:
        """A sync filter on the calling thread."""
        if self.magic is not None:
            # Fast path: no kwargs dict (``__post_init__`` already gives it none). magic-filter
            # 2.x caches its compiled runner on the filter, so this is the whole cost
            return self._checked(self.callback(event))
        return self._checked(self.callback(event, **self._prepare_kwargs(data)))

    async def call_resolved(self, plan: ResolutionPlan, event: Any, data: dict[str, Any]) -> Any:
        return self._checked(await super().call_resolved(plan, event, data))

    async def call_inline_resolved(
        self, plan: ResolutionPlan, event: Any, data: dict[str, Any]
    ) -> Any:
        """A sync filter on the loop, after ``plan``'s parameters are resolved."""
        return self._checked(self.callback(event, **await self.resolve_kwargs(plan, data)))

    def _checked(self, result: Any) -> Any:
        if type(result) in _PLAIN_RESULTS:
            return result
        if inspect.isawaitable(result):
            # An awaitable is truthy: never let it pass as a match. Nothing is awaited or
            # cancelled; only a coroutine is closed, so it leaves no "never awaited" warning
            if inspect.iscoroutine(result):
                result.close()
            msg = (
                f"Filter {self.magic if self.magic is not None else self.callback!r} "
                "returned an awaitable instead of a result. "
                "Declare async filters with `async def`; sync filters must return a bool or a dict"
            )
            raise TypeError(msg)
        return result


@dataclass
class HandlerObject(CallableObject):
    filters: list[FilterObject] | None = None
    flags: dict[str, Any] = field(default_factory=dict)
    middlewares: tuple[Callable[[Any], Any], ...] = ()
    """Per-handler middlewares (D40), adapted to ``(ctx)``: the innermost part of the chain."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.flags.update(extract_flags_from_object(inspect.unwrap(self.callback)))

    async def check(self, *args: Any, **kwargs: Any) -> tuple[bool, dict[str, Any]]:
        if not self.filters:
            return True, kwargs
        for event_filter in self.filters:
            check = await event_filter.call(*args, **kwargs)
            if not check:
                return False, kwargs
            if isinstance(check, dict):
                kwargs.update(check)
        return True, kwargs

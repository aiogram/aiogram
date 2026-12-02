"""aiogram 4.0 adapter (B-02): the native side of the B gate workloads.

The A-05 cases still use the 3.x API, which dev-4.x ships unchanged next to the spike, so the
functions they call are the 3.x adapter's. The gate workloads (``benchmarks/cases/gate.py``) call
only ``GATE``: the spike plans (B-04..B-12) add the native hooks there as they land, and a
workload with an absent hook reports ``missing``. A 3.x function never stands in for a hook.

Hook names and signatures are those of ``aiogram3.GATE``; ``cases/gate.py`` lists which
workload needs which.
"""

from __future__ import annotations

import importlib
import os
import pickle
from collections.abc import Callable
from typing import Any, NamedTuple

from benchmarks.adapters import aiogram3 as _aiogram3
from benchmarks.adapters.aiogram3 import *  # noqa: F403  the A-05 cases run on the 3.x API
from benchmarks.harness import Missing

from aiogram import F

try:
    _native: Any = importlib.import_module("aiogram._core.decode")
    _views: Any = importlib.import_module("aiogram._core.views")
except ImportError:  # a tree without the spike: every gate workload stays `missing`
    _native = _views = None
try:  # B-08
    _registry: Any = importlib.import_module("aiogram._core.registry")
except ImportError:
    _registry = None


def _decode_update(raw: bytes) -> Any:
    """B-05: one update body to its view. 3.x's decode path ends in the ``event_type`` lookup;
    the native counterpart is ``routing_keys()``, which the router reads (a superset of it)."""
    update = _native.decode_update(raw)
    update.routing_keys()
    return update


class _Response(NamedTuple):
    """The batch as the cases walk it (``result[0].message``, as on 3.x's ``Response``)."""

    result: tuple[Any, ...]


def _response_decoder(method: str, status: int) -> Callable[[str], Any]:
    """B-05: the ``getUpdates`` response path; other methods are B-09's (``missing``)."""
    if method != "getUpdates" or status != 200:  # noqa: PLR2004  the HTTP status of an ok body
        raise Missing(f"response_decoder: {method} {status} is B-09")
    decode = _native.decode_updates_response
    return lambda content: _Response(decode(content.encode()))


class _GateBot:
    """A view's bot can be any object (B-07); B-09's shortcut workload brings a real one."""


# B-07: `decode_bound` binds to the first, `remount` to the second, since `as_` with the view's own
# bot returns the object itself and would time a no-op
_BOTS = (_GateBot(), _GateBot())


# B-10 `*_ext.rs` getters: computed from fields, not fields, so the walk skips them
# (tests/test_benchmarks_gate.py derives the same set from the `*_ext.pyi` fragments)
DERIVED = frozenset({"full_name", "html_text"})


def _materialise(view: Any) -> Any:
    """Read every field getter of the tree once (opaque fields raise ``NotImplementedError``)."""
    seen = [view]
    while seen:
        obj = seen.pop()
        for name, attr in vars(type(obj)).items():
            if (
                not hasattr(attr, "__get__")
                or name.startswith("_")
                or name in {"raw", "raw_json", *DERIVED}
            ):
                continue
            try:
                value = getattr(obj, name)
            except NotImplementedError:
                continue
            if isinstance(value, tuple):
                seen.extend(
                    v for row in value for v in (row if isinstance(row, tuple) else (row,))
                )
            elif type(value).__module__ == "aiogram.types":
                seen.append(value)
    return view


def _subclass_decoder() -> Callable[[bytes], Any]:
    """B-08 (``subclass.instantiate``): the decoder builds a registered ``Update`` subclass, the
    counterpart of 3.x's ``_SubUpdate.model_validate_json``. ``subclass_reset`` undoes it."""

    class _SubUpdate(_views.Update):
        pass

    _registry.register(_views.Update, _SubUpdate)
    return _native.decode_update  # type: ignore[no-any-return]


def _register_unrelated() -> Callable[[], None]:
    """B-08: a registry entry for a type no corpus update decodes (``ReplyParameters``); returns
    its undo (``registry.access.first.update.realistic`` in ``benchmarks/cases/gate.py``)."""

    class _SubReplyParameters(_views.ReplyParameters):
        pass

    _registry.register(_views.ReplyParameters, _SubReplyParameters)
    return lambda: _registry.register(_views.ReplyParameters, _views.ReplyParameters)


GATE: dict[str, Callable[..., Any]] = {}
GATE |= (
    {}
    if _native is None
    else {
        "decode_update": _decode_update,
        "response_decoder": _response_decoder,
        "materialise": _materialise,
        # `.raw` is the received tree as a fresh dict (D108), the counterpart of 3.x's dump
        "raw_and_dict": lambda update: (update, update.raw),
        # the magic filter is framework code, the same on both sides; it reads the view's getters
        "text_eq_resolver": lambda value: (F.message.text == value).resolve,
        # B-06: the native serialization API; pickle carries `raw_json` (D108)
        "to_json": lambda update: update.to_json(),
        "to_dict": lambda update: update.to_dict(),
        "pickle_round_trip": lambda update: pickle.loads(pickle.dumps(update)),  # noqa: S301
        # B-06: keyword construction from a wire-shaped tree (no gate.toml workload yet)
        "construct": lambda data: _views.Update(**data),
        # B-07: a new bound view over the same data is the dispatcher remount (D103)
        "decode_bound": lambda raw: _native.decode_update(raw, _BOTS[0]),
        "remount": lambda update: update.as_(_BOTS[1]),
    }
)
GATE |= (
    {}
    if _registry is None
    else {
        "subclass_decoder": _subclass_decoder,
        # native only: the registry is process-wide, so the case undoes its entry on close
        "subclass_reset": lambda: _registry.register(_views.Update, _views.Update),
        "register_unrelated": _register_unrelated,
    }
)


async def _pass(ctx: Any) -> Any:
    """A no-op middleware on the 4.x protocol (E-06)."""
    return await ctx.next()


# BENCH_MIDDLEWARE=3x registers the 3.x `(handler, event, data)` no-op instead, which 4.x runs
# through its deprecation adapter (E-06 measures what that adapter costs). A dev-4.x tree from
# before E-06 has no MiddlewareContext and gets the 3.x no-op too.
_HAS_CONTEXT = hasattr(
    importlib.import_module("aiogram.dispatcher.middlewares.base"), "MiddlewareContext"
)
_MIDDLEWARE = (
    _pass if _HAS_CONTEXT and os.environ.get("BENCH_MIDDLEWARE") != "3x" else _aiogram3._pass
)


def build_dispatch(
    topology: dict[str, Any], updates: dict[str, Any], fsm: bool
) -> tuple[Callable[[], Any], Callable[[], Any]]:
    """:func:`aiogram3.build_dispatch` with the 4.x ``pass`` middleware."""
    return _aiogram3.build_dispatch(topology, updates, fsm, middleware=_MIDDLEWARE)

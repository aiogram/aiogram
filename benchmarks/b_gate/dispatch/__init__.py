"""End-to-end dispatch harness (B-12): the tag's 3.x ``Dispatcher`` on a ``routing/*.toml`` router.

Both sides of the ``dispatch.*`` gate workloads build the same router from the same package, the
A-06 tag's aiogram: the 3.x side runs it as ``aiogram`` in the tag's venv (``compare``'s base),
the native side as ``aiogram_tag`` (:mod:`.scratch`) next to this tree's ``_core``. Only the
update objects differ: 3.x pydantic models or native views, decoded by the side's ``decode``.

Each timed call dispatches freshly decoded updates (decoded untimed, kind ``fresh``), so a native
view pays its first access inside the dispatch, as a real bot's new update does. The handlers
read what a real handler reads (text, sender id, chat id, the first entity) and return their id;
none calls the Bot API.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Coroutine
from types import ModuleType
from typing import Any, NamedTuple

TOKEN = "42:TEST-TOKEN-FOR-BENCHMARKS-0000000000"  # fabricated, matches no real bot
UNHANDLED = "unhandled"


class Cell(NamedTuple):
    make: Callable[[], list[Any]]  # decodes fresh updates (untimed)
    read: Callable[[list[Any]], Coroutine[Any, Any, None]]  # dispatches them (timed)
    outcomes: Callable[[], Coroutine[Any, Any, list[str]]]  # handler id or "unhandled" each
    expected: list[str]  # the events' `expect`


def _patched(payload: dict[str, Any], patch: dict[str, Any]) -> bytes:
    payload = copy.deepcopy(payload)
    for dotted, value in patch.items():
        *path, last = dotted.split(".")
        node = payload
        for key in path:
            node = node[key]
        node[last] = value
    return json.dumps(payload).encode()


def _handler(handler_id: str) -> Callable[[Any], Coroutine[Any, Any, str]]:
    async def handler(message: Any) -> str:
        message.text  # noqa: B018  user-code attribute reads (D26)
        message.from_user.id  # noqa: B018
        message.chat.id  # noqa: B018
        if entities := message.entities:
            entities[0].type  # noqa: B018
        return handler_id

    return handler


async def _pass(handler: Any, event: Any, data: dict[str, Any]) -> Any:
    return await handler(event, data)


def build_dispatcher(ns: ModuleType, topology: dict[str, Any], fsm: bool) -> Any:
    """The topology's routers on the package ``ns`` (the tag's aiogram, under either name)."""
    command = ns.filters.Command
    routers: dict[str, Any] = {}
    for spec in topology["router"]:
        if "parent" not in spec:
            storage = ns.fsm.storage.memory.MemoryStorage()
            router = ns.Dispatcher(storage=storage, disable_fsm=not fsm)
        else:
            router = ns.Router(name=spec["name"])
            routers[spec["parent"]].include_router(router)
        routers[spec["name"]] = router
        for mw in spec.get("outer_middlewares", []):
            router.observers[mw["event"]].outer_middleware(_middleware(mw))
        for mw in spec.get("inner_middlewares", []):
            router.observers[mw["event"]].middleware(_middleware(mw))
        for handler in spec.get("handler", []):
            filters = [_filter(ns, command, f) for f in handler.get("filters", [])]
            router.observers[handler["event"]].register(_handler(handler["id"]), *filters)
    return next(iter(routers.values()))


# the bench builds only these kinds (benchmarks/AGENTS.md); others carry `bench = false`
def _middleware(spec: dict[str, Any]) -> Any:
    if spec["kind"] != "pass":
        msg = f"unknown middleware kind {spec['kind']!r}"
        raise ValueError(msg)
    return _pass


def _filter(ns: ModuleType, command: Any, spec: dict[str, Any]) -> Any:
    if spec["kind"] == "command":
        return command(*spec["commands"])
    if spec["kind"] == "text_eq":
        return ns.F.text == spec["value"]
    msg = f"unknown filter kind {spec['kind']!r}"
    raise ValueError(msg)


def prepare(
    ns: ModuleType,
    topology: dict[str, Any],
    updates: dict[str, Any],
    *,
    fsm: bool,
    position: str | None,
    decode: Callable[[bytes, Any], Any],
    routing_keys: bool = False,
) -> Cell:
    """One workload cell: the updates are the ``[[event]]`` named ``position``, or every event.

    ``routing_keys`` also calls the native ``update.routing_keys()`` once per update inside
    ``read`` (the informational variant). Everything async runs on the caller's loop: the tag's
    isolation locks bind to the first loop that uses them.
    """
    events = [e for e in topology["event"] if position is None or e["name"] == position]
    if not events:
        msg = f"no [[event]] named {position!r}"
        raise LookupError(msg)
    bot = ns.Bot(TOKEN)
    dp = build_dispatcher(ns, topology, fsm)
    raws = [_patched(updates[e["update"]], e.get("patch", {})) for e in events]
    feed, unhandled = dp.feed_update, ns.dispatcher.event.bases.UNHANDLED

    def make() -> list[Any]:
        return [decode(raw, bot) for raw in raws]

    async def read(batch: list[Any]) -> None:
        for update in batch:
            if routing_keys:
                update.routing_keys()
            await feed(bot, update)

    async def outcomes() -> list[str]:
        results = [await feed(bot, update) for update in make()]
        return [UNHANDLED if r is unhandled else r for r in results]

    return Cell(make, read, outcomes, [e["expect"] for e in events])


def check(got: list[str], expected: list[str]) -> None:
    if got != expected:
        msg = f"handler outcomes {got} != expected {expected}"
        raise AssertionError(msg)

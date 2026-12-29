"""B-13 direction 3 (informational, never judged): where the native side of
``dispatch.routing.52-handlers`` loses time against the 3.x side.

Both sides run in this one process through the same tag dispatcher, set up as the native side of
:mod:`benchmarks.b_gate.dispatch` is (``aiogram_tag`` + the ``isinstance`` shims): the 3.x
updates are the tag's pydantic models, the native ones this tree's views. The variants patch in
memory only; no file under the judge's measured trees changes. Sections of the document:

- ``cells``: us per dispatch of every cell per side, timed as the gate's ``fresh`` kind (pools
  decoded untimed, gc off), the sides interleaved; ``fit``: each side's per-update intercept and
  per-handler slope over ``first`` / ``mid`` / ``last``.
- ``tables``: every cell per harness: ``as-is`` is the round-1 one (every tag type check goes
  through the ABC shim; ``cells`` holds it), ``memo-shim`` memoises the ABC answer per type (the
  cheapest Python shim), ``own-class`` is the harness since D124 (``Command`` and
  ``UserContextMiddleware`` check the native class first, as 4.x code does); ``median_ratio``
  per table, the gate's median rule. ``variants``: ``last``, ``fsm=on`` per table, plus
  ``no-reads`` (round 1, the handlers read nothing) and ``own-class+no-reads`` (what is left).
- ``reads``: attribute reads and ``__instancecheck__`` calls of one round-1 dispatch per side and
  position; ``replay``: us to replay the ``last``, ``fsm=on`` reads on fresh updates (the getter
  share, first access included).
- ``ops``: per-call costs (the B-13 M2 microbenchmark).

    python -m benchmarks.b_gate.attribution --out benchmarks/results/attribution/<file>.json
"""

from __future__ import annotations

import argparse
import gc
import importlib
import inspect
import json
import statistics
import sys
import time
import timeit
import warnings
from abc import ABCMeta
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmarks.adapters import aiogram4 as native
from benchmarks.b_gate import dispatch
from benchmarks.b_gate.dispatch import scratch
from benchmarks.harness import PACKAGE, Corpus, load_gate, process_env, tree_env
from benchmarks.worker import new_loop

WORKLOAD = "dispatch.routing.52-handlers"
SIDES = ("3.x", "native")
CLASSES = ("Update", "Message", "Chat", "User", "MessageEntity")  # in replay order
TABLES = ("as-is", "memo-shim", "own-class")  # variants timed on every cell
HOLDS = {
    "message": "Message",
    "chat": "Chat",
    "from_user": "User",
}  # attribute -> class it returns


def passed(topology: dict[str, Any], position: str) -> int:
    """Handlers an update of ``position`` passes, the matching one included: a router's own
    handlers first, then its children depth-first, as the dispatcher walks them."""
    children: dict[str | None, list[dict[str, Any]]] = {}
    for router in topology["router"]:
        children.setdefault(router.get("parent"), []).append(router)

    def walk(parent: str | None) -> Iterator[dict[str, Any]]:
        for router in children.get(parent, []):
            yield router
            yield from walk(router["name"])

    handlers = [h for router in walk(None) for h in router.get("handler", [])]
    if {h["event"] for h in handlers} != {"message"}:
        msg = "only message-handler topologies are counted"
        raise ValueError(msg)
    ids = [h["id"] for h in handlers]
    (event,) = [e for e in topology["event"] if e["name"] == position]
    return len(ids) if event["expect"] == dispatch.UNHANDLED else ids.index(event["expect"]) + 1


def fit(points: list[tuple[int, float]]) -> dict[str, float]:
    """Least-squares ``us = intercept + slope * handlers`` over ``(handlers, us)`` points."""
    slope, intercept = statistics.linear_regression(*zip(*points, strict=True))
    return {"intercept_us": round(intercept, 3), "slope_ns": round(slope * 1e3, 2)}


def readable(cls: type, name: str) -> bool:
    """A data attribute (pydantic field or native getter), not a private name, property or
    method."""
    if name.startswith("_"):
        return False
    found = inspect.getattr_static(cls, name, None)
    return found is None or inspect.isgetsetdescriptor(found) or inspect.ismemberdescriptor(found)


def replay_plan(counts: Counter[str], classes: dict[str, type]) -> list[tuple[str, str, int]]:
    """``(class, attribute, reads)`` of the data attributes, holders first."""
    plan = []
    for key, n in counts.items():
        cls_name, _, attr = key.partition(".")
        if cls_name in classes and readable(classes[cls_name], attr):
            plan.append((cls_name, attr, n))
    return sorted(plan, key=lambda p: (CLASSES.index(p[0]), p[1]))


def replay(update: Any, plan: list[tuple[str, str, int]]) -> None:
    held = {"Update": update}
    for cls_name, attr, n in plan:
        if (obj := held.get(cls_name)) is None:
            continue
        for _ in range(n):
            value = getattr(obj, attr)
        if attr in HOLDS:
            held[HOLDS[attr]] = value
        elif attr == "entities" and value:
            held["MessageEntity"] = value[0]


class Bench:
    def __init__(self, loop_name: str, pool: int, rounds: int) -> None:
        self.loop_name, self.loop = new_loop(loop_name)
        self.pool, self.rounds = pool, rounds
        self.tag = scratch.load()
        corpus = Corpus()
        (workload,) = [w for w in load_gate()["workload"] if w["id"] == WORKLOAD]
        self.topology = corpus.toml(workload["inputs"][0]["id"])
        self.updates = {e["update"]: corpus.json(e["update"]) for e in self.topology["event"]}
        self.positions: list[str] = workload["positions"]

    def pydantic(self, raw: bytes, bot: Any) -> Any:
        return self.tag.types.Update.model_validate_json(raw, context={"bot": bot})

    def cells(self, position: str, fsm: bool) -> dict[str, dispatch.Cell]:
        """Both sides of one cell; the native one (re)installs the shims, as the gate's does."""
        args = (self.topology, self.updates)
        sides = {
            "3.x": dispatch.prepare(
                self.tag, *args, fsm=fsm, position=position, decode=self.pydantic
            ),
            "native": native.GATE["dispatch"](
                *args, fsm=fsm, position=position, routing_keys=False
            ),
        }
        for cell in sides.values():
            dispatch.check(self.loop.run_until_complete(cell.outcomes()), cell.expected)
        return sides

    def sample(self, cell: dispatch.Cell) -> float:
        batches = [cell.make() for _ in range(self.pool)]

        async def run() -> None:
            for batch in batches:
                await cell.read(batch)

        gc.collect()
        gc.disable()
        try:
            started = time.perf_counter()
            self.loop.run_until_complete(run())
            return (time.perf_counter() - started) / self.pool * 1e6
        finally:
            gc.enable()

    def interleaved(self, fns: dict[str, Callable[[], float]]) -> dict[str, Any]:
        """Median us per side and the median of the paired native / 3.x ratios."""
        for fn in fns.values():
            fn()  # warm-up
        got: dict[str, list[float]] = {k: [] for k in fns}
        for r in range(self.rounds):
            for k in list(fns) if r % 2 == 0 else list(fns)[::-1]:
                got[k].append(fns[k]())
        ratios = [n / p for p, n in zip(got["3.x"], got["native"], strict=True)]
        out: dict[str, Any] = {k: round(statistics.median(v), 3) for k, v in got.items()}
        out["ratio"] = round(statistics.median(ratios), 4)
        out["gap_us"] = round(out["native"] - out["3.x"], 3)
        return out

    def timed_cell(self, sides: dict[str, dispatch.Cell]) -> dict[str, Any]:
        return self.interleaved({k: lambda c=c: self.sample(c) for k, c in sides.items()})

    # -- variants ----------------------------------------------------------------------------

    @contextmanager
    def memo_shim(self) -> Iterator[None]:
        meta = type(self.tag.types.TelegramObject)
        saved, check, seen = vars(meta)["__instancecheck__"], ABCMeta.__instancecheck__, {}

        def memo(cls: type, obj: Any) -> bool:
            key = (cls, type(obj))
            if (hit := seen.get(key)) is None:
                hit = seen[key] = check(cls, obj)
            return hit  # type: ignore[no-any-return]

        meta.__instancecheck__ = memo  # type: ignore[method-assign,assignment]
        try:
            yield
        finally:
            meta.__instancecheck__ = saved  # type: ignore[method-assign]

    @contextmanager
    def shim_only(self) -> Iterator[None]:
        """The round-1 harness: the shims without D124's own-class checks (built inside)."""
        saved = scratch._OWN_CLASS
        for module_name, name in saved:  # a D124 cell built before leaves them patched
            module = importlib.import_module(f"{scratch.NAME}.{module_name}")
            setattr(module, name, getattr(self.tag.types, name))
        scratch._OWN_CLASS = ()
        try:
            yield
        finally:
            scratch._OWN_CLASS = saved

    @contextmanager
    def no_reads(self) -> Iterator[None]:
        saved = dispatch._handler

        def handler(handler_id: str) -> Callable[[Any], Any]:
            async def read_nothing(message: Any) -> str:
                return handler_id

            return read_nothing

        dispatch._handler = handler  # type: ignore[assignment]
        try:
            yield
        finally:
            dispatch._handler = saved  # type: ignore[assignment]

    def timed_variant(self, name: str, position: str, fsm: bool) -> dict[str, Any]:
        """One cell under a variant: (patches before building, patches after building)."""
        plans: dict[str, tuple[list[Any], list[Any]]] = {
            "as-is": ([self.shim_only], []),
            # after: building reinstalls ABCMeta's check
            "memo-shim": ([self.shim_only], [self.memo_shim]),
            "own-class": ([], []),  # the harness since D124
            "no-reads": ([self.shim_only, self.no_reads], []),
            "own-class+no-reads": ([self.no_reads], []),
        }
        before, after = plans[name]
        with ExitStack() as stack:
            for patch in before:
                stack.enter_context(patch())
            sides = self.cells(position, fsm)
            for patch in after:
                stack.enter_context(patch())
            return self.timed_cell(sides)

    def table(self, name: str) -> dict[str, Any]:
        """Every cell of the workload under a variant."""
        return {
            f"position={p},fsm={'on' if fsm else 'off'}": self.timed_variant(name, p, fsm)
            for fsm in (True, False)
            for p in self.positions
        }

    # -- reads -------------------------------------------------------------------------------

    def _view_classes(self) -> dict[str, type]:
        views = native._views
        classes = {name: getattr(views, name) for name in CLASSES}
        classes["Update"] = scratch.update_class(self.tag, views)  # as the native cell registers
        return classes

    def reads(self, position: str) -> dict[str, Counter[str]]:
        """Attribute reads and ``__instancecheck__`` calls of one dispatch, per side."""
        with self.shim_only():  # the round-1 harness, whose checks are counted
            return self._reads(position)

    def _reads(self, position: str) -> dict[str, Counter[str]]:
        counts = {side: Counter[str]() for side in SIDES}
        current: list[Counter[str]] = []
        sides = self.cells(position, fsm=True)  # installs the shims and the native Update
        registry, views = native._registry, native._views
        meta = type(self.tag.types.TelegramObject)
        check = vars(meta)["__instancecheck__"]

        def counted_check(cls: type, obj: Any) -> bool:
            if current:
                current[0]["__instancecheck__"] += 1
            return check(cls, obj)  # type: ignore[no-any-return]

        def counting(base: type, name: str) -> type:
            def get(self: Any, attr: str) -> Any:
                if current:
                    current[0][f"{name}.{attr}"] += 1
                # the base's lookup, past this counting override
                return base.__getattribute__(self, attr)  # noqa: PLC2801

            return type(name, (base,), {"__slots__": (), "__getattribute__": get})

        patched: list[type] = []
        try:
            for name, base in self._view_classes().items():
                registry.register(getattr(views, name), counting(base, name))
            for cls in (getattr(self.tag.types, name) for name in CLASSES):
                assert "__getattribute__" not in vars(cls), cls  # restored below by `del`
                original = cls.__getattribute__

                def get(
                    self: Any, attr: str, _original: Any = original, _name: str = cls.__name__
                ) -> Any:
                    if current:
                        current[0][f"{_name}.{attr}"] += 1
                    return _original(self, attr)

                cls.__getattribute__ = get
                patched.append(cls)
            meta.__instancecheck__ = counted_check  # type: ignore[method-assign,assignment]
            for side, cell in sides.items():
                batch = cell.make()
                current.append(counts[side])
                self.loop.run_until_complete(cell.read(batch))
                current.clear()
        finally:
            meta.__instancecheck__ = check  # type: ignore[method-assign]
            for cls in patched:
                del cls.__getattribute__
            for name in CLASSES:
                registry.register(getattr(views, name), getattr(views, name))
            native.GATE["dispatch_reset"]()
        return counts

    def replay(self, counts: dict[str, Counter[str]]) -> dict[str, Any]:
        sides = self.cells("last", fsm=True)
        classes = {
            "3.x": {name: getattr(self.tag.types, name) for name in CLASSES},
            "native": self._view_classes(),
        }
        plans = {side: replay_plan(counts[side], classes[side]) for side in SIDES}
        # like work only: an attribute one side reads as data and the other not (the native
        # `bot` getter, a 3.x property) is left out of both
        shared = set.intersection(*({(c, a) for c, a, _ in plan} for plan in plans.values()))
        plans = {side: [p for p in plan if p[:2] in shared] for side, plan in plans.items()}

        def timed(side: str) -> float:
            updates = [sides[side].make()[0] for _ in range(self.pool)]
            gc.collect()
            gc.disable()
            try:
                started = time.perf_counter()
                for update in updates:
                    replay(update, plans[side])
                return (time.perf_counter() - started) / self.pool * 1e6
            finally:
                gc.enable()

        out = self.interleaved({side: lambda s=side: timed(s) for side in SIDES})
        out["plan"] = {side: [list(p) for p in plans[side]] for side in SIDES}
        return out

    # -- ops (M2) ----------------------------------------------------------------------------

    def ops(self) -> list[dict[str, Any]]:
        sides = self.cells("last", fsm=True)
        pyd, nat = (sides[side].make()[0].message for side in SIDES)
        message, ftext = self.tag.types.Message, self.tag.F.text == "t51"
        cases = {
            "isinstance(msg, tag Message) [Command filter]": (
                lambda: isinstance(pyd, message),
                lambda: isinstance(nat, message),
            ),
            "isinstance(msg, its own class) [what 4.x runs]": (
                lambda: isinstance(pyd, type(pyd)),
                lambda: isinstance(nat, type(nat)),
            ),
            "msg.text (warm)": (lambda: pyd.text, lambda: nat.text),
            "(F.text == 't51').resolve(msg)": (
                lambda: ftext.resolve(pyd),
                lambda: ftext.resolve(nat),
            ),
        }
        rows = []
        for name, fns in cases.items():
            best = []
            for fn in fns:
                timer = timeit.Timer(fn)
                n, _ = timer.autorange()
                best.append(min(timer.repeat(7, n)) / n * 1e9)
            rows.append({"op": name, "3.x_ns": round(best[0], 1), "native_ns": round(best[1], 1)})
        return rows

    def run(self) -> dict[str, Any]:
        try:
            return self._measure()
        finally:
            native.GATE["dispatch_reset"]()

    def _measure(self) -> dict[str, Any]:
        handlers = {p: passed(self.topology, p) for p in self.positions}
        tables = {name: self.table(name) for name in TABLES}
        cells, last = tables["as-is"], "position=last,fsm=on"
        fits = {
            f"{side},fsm={f}": fit(
                [
                    (handlers[p], cells[f"position={p},fsm={f}"][side])
                    for p in ("first", "mid", "last")
                ]
            )
            for side in SIDES
            for f in ("on", "off")
        }
        variants = {name: table[last] for name, table in tables.items()}
        for name in ("no-reads", "own-class+no-reads"):
            variants[name] = self.timed_variant(name, "last", fsm=True)
        reads = {p: self.reads(p) for p in self.positions}
        return {
            "handlers": handlers,
            "cells": cells,
            "fit": fits,
            "tables": {name: tables[name] for name in TABLES[1:]},
            "median_ratio": {
                name: round(statistics.median(c["ratio"] for c in table.values()), 4)
                for name, table in tables.items()
            },
            "variants": variants,
            "reads": {
                p: {s: dict(sorted(c.items())) for s, c in r.items()} for p, r in reads.items()
            },
            "replay": self.replay(reads["last"]),
            "ops": self.ops(),
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.b_gate.attribution", description=__doc__
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--loop", choices=["auto", "asyncio", "uvloop"], default="auto")
    parser.add_argument("--pool", type=int, default=200, help="updates per timed pass")
    parser.add_argument("--rounds", type=int, default=21, help="interleaved passes per side")
    args = parser.parse_args()
    # every cell re-registers the native Update subclass, as the gate's case does once
    warnings.filterwarnings("ignore", "replacing the registered", RuntimeWarning)
    bench = Bench(args.loop, args.pool, args.rounds)
    result = bench.run()
    env = process_env(bench.loop_name, Corpus())
    env.update(tree_env(PACKAGE.parent))
    doc = {
        "schema": 1,
        "kind": "attribution",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "argv": sys.argv,
        "env": env,
        "workload": WORKLOAD,
        "pool": args.pool,
        "rounds": args.rounds,
        **result,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    lines = [
        f"{label:34} 3.x {c['3.x']:9.3f}  native {c['native']:9.3f}  ratio {c['ratio']}\n"
        for label, c in result["cells"].items()
    ]
    lines += [
        f"last,fsm=on {name:22} gap {c['gap_us']:+8.3f} us  ratio {c['ratio']}\n"
        for name, c in result["variants"].items()
    ]
    replayed = result["replay"]
    lines.append(f"fit {json.dumps(result['fit'])}\n")
    lines.append(f"median of the cell ratios {json.dumps(result['median_ratio'])}\n")
    lines.append(
        f"replay of the reads: 3.x {replayed['3.x']} us, native {replayed['native']} us\n"
    )
    sys.stdout.writelines(lines)


if __name__ == "__main__":
    main()

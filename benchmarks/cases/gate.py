"""The B gate workloads (B-02): one case per ``benchmarks/b_gate/gate.toml`` workload, by its id.

Each case reaches aiogram only through the side adapter's ``GATE`` hooks; a hook the adapter
lacks makes the workload ``missing`` on that side (``aiogram4`` before the spike lands), and the
3.x ``NOT_APPLICABLE`` marker makes it ``n/a`` (native-only checks). Every result carries the
workload's inputs (id + sha256), ``gated`` and the threshold ratio kind, measured or not.

Hooks per metric:

| metric       | hooks                                                              |
|--------------|--------------------------------------------------------------------|
| parse        | ``decode_update(raw)``; ``path = "response"``: ``response_decoder`` |
| first_access | ``decode_update``; the ``access`` paths are read by the case        |
| warm_access  | ``decode_update``                                                  |
| filter       | ``decode_update``, ``text_eq_resolver(value) -> resolve(update)``   |
| memory       | ``decode_update`` / ``response_decoder``; ``materialise``,          |
|              | ``raw_and_dict`` for the materialised / raw workloads              |
| sustained    | ``decode_update``                                                  |
| encode       | ``build_method(request, files)``, ``encoder(defaults) -> encode``,  |
|              | ``encode(method) -> bytes`` (``defaults``: the fixture's bot ones)  |
| remount      | ``decode_bound(raw)``, ``remount(update) -> new bound view``        |
| serialise    | ``decode_update``; ``to_json`` / ``to_dict`` / ``pickle_round_trip`` |
| shortcut     | ``decode_bound(raw)`` (bound to a bot); ``message.answer(text=)``   |
| subclass     | ``subclass_decoder() -> decode(raw)``; native ``subclass_reset()``   |
|              | undoes the registration when the case closes                       |
| dispatch     | ``dispatch(topology, updates, fsm=, position=, routing_keys=)``     |
|              | -> ``benchmarks.b_gate.dispatch.Cell``; native ``dispatch_reset()`` |
|              | undoes the process-wide shims when the case closes (B-12)          |
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from benchmarks.b_gate.dispatch import check
from benchmarks.harness import REGISTRY, Ctx, Missing, NotApplicable, compile_path, load_gate

SPEC = load_gate()
N = SPEC["memory"]["n"]
# metric -> case kind
KINDS: dict[str, str] = {
    "parse": "time",
    "first_access": "fresh",
    "warm_access": "fresh",
    "filter": "time",
    "memory": "rss",
    "sustained": "sustained",
    "encode": "time",
    "remount": "time",
    "serialise": "time",
    "shortcut": "time",
    "subclass": "time",
    "dispatch": "fresh",  # freshly decoded updates, dispatched in the timed pass (B-12)
}
SERIALISE = {
    "serialise.to_json": "to_json",
    "serialise.to_dict": "to_dict",
    "serialise.pickle": "pickle_round_trip",
}


def hooks(ctx: Ctx, *names: str) -> list[Callable[..., Any]]:
    """The adapter's GATE hooks, or Missing / NotApplicable for the whole workload."""
    gate: dict[str, Callable[..., Any]] = getattr(ctx.adapter, "GATE", {})
    absent = [name for name in names if name not in gate]
    if absent:
        raise Missing(", ".join(absent))
    found = [gate[name] for name in names]
    if any(hook is getattr(ctx.adapter, "NOT_APPLICABLE", None) for hook in found):
        raise NotApplicable(", ".join(names))
    return found


def readers(paths: list[str]) -> Callable[[Any], None]:
    compiled = [compile_path(p) for p in paths]

    def read(obj: Any) -> None:
        for path in compiled:
            path(obj)

    return read


def _decoder(ctx: Ctx, workload: dict[str, Any]) -> Callable[[], Any]:
    """Decode the workload's first input once: a single update, or a response envelope."""
    input_id = workload["inputs"][0]["id"]
    entry = ctx.entry(input_id)
    if entry["kind"] == "response":
        (make,) = hooks(ctx, "response_decoder")
        decode = make(entry["method"], entry["status"])
        content = ctx.bytes(input_id).decode("utf-8")
        return lambda: decode(content)
    (decode,) = hooks(ctx, "decode_update")
    raw = ctx.bytes(input_id)
    return lambda: decode(raw)


def setup_for(workload: dict[str, Any]) -> Callable[[Ctx], Any]:  # noqa: C901, PLR0911  one branch per metric
    metric, wid = workload["metric"], workload["id"]
    paths = workload.get("access", [])

    def setup(ctx: Ctx) -> Any:  # noqa: PLR0914  one branch per metric
        for item in workload["inputs"]:  # every input is named in the result, used or not
            ctx.entry(item["id"])
        if metric in {"parse", "sustained"}:
            return _decoder(ctx, workload)
        if metric == "first_access":
            return _decoder(ctx, workload), readers(paths)
        if metric == "warm_access":
            read = readers(paths)
            make = _decoder(ctx, workload)

            def make_warm() -> Any:  # the first read happens here, untimed
                obj = make()
                read(obj)
                return obj

            return make_warm, read
        if metric == "filter":
            (resolver,) = hooks(ctx, "text_eq_resolver")
            update, resolve = _decoder(ctx, workload)(), resolver("x")
            return lambda: resolve(update)
        if metric == "memory":
            return _retained(ctx, workload)
        if metric == "encode":
            build, encoder = hooks(ctx, "build_method", "encoder")
            request = ctx.toml(workload["inputs"][0]["id"])
            method, encode = build(request, ctx.file), encoder(request.get("defaults", {}))
            return lambda: encode(method)
        if metric == "remount":
            decode, remount = hooks(ctx, "decode_bound", "remount")
            update = decode(ctx.bytes(ctx.variant["input"]))
            return lambda: remount(update)
        if metric == "serialise":
            hooks(ctx, "decode_update")
            (dump,) = hooks(ctx, SERIALISE[wid])
            update = _decoder(ctx, workload)()
            return lambda: dump(update)
        if metric == "shortcut":
            (decode,) = hooks(ctx, "decode_bound")
            message = decode(ctx.bytes(workload["inputs"][-1]["id"])).message
            if not hasattr(message, "answer"):  # B-07 brings `decode_bound`, B-09 the shortcut
                raise Missing("shortcut: message.answer is B-09")
            return lambda: message.answer(text="hi")
        if metric == "subclass":
            (subclass_decoder,) = hooks(ctx, "subclass_decoder")
            raw = ctx.bytes(workload["inputs"][0]["id"])  # before the registration it pairs with
            decode = subclass_decoder()
            reset = getattr(ctx.adapter, "GATE", {}).get("subclass_reset")
            if reset is not None:  # B-08: the native registry is process-wide
                ctx.on_close(reset)
            return lambda: decode(raw)
        return _dispatch(ctx, workload)

    return setup


def _dispatch(ctx: Ctx, workload: dict[str, Any]) -> Any:
    """B-12: ``(make, read)`` over the tag's dispatcher, outcomes checked against ``expect``."""
    (dispatch,) = hooks(ctx, "dispatch")
    topology = ctx.toml(workload["inputs"][0]["id"])
    cell = dispatch(
        topology,
        {e["update"]: ctx.json(e["update"]) for e in topology["event"]},
        fsm=ctx.variant.get("fsm", "on") == "on",
        position=ctx.variant.get("position"),
        routing_keys=workload["id"].endswith(".routing-keys"),
    )
    reset = getattr(ctx.adapter, "GATE", {}).get("dispatch_reset")
    if reset is not None:  # the native shims are process-wide
        ctx.on_close(reset)
    check(ctx.run(cell.outcomes()), cell.expected)
    return cell.make, cell.read


def _retained(ctx: Ctx, workload: dict[str, Any]) -> Callable[[], Any]:
    """What one retained object is, per memory workload (gate.toml comments)."""
    make, wid = _decoder(ctx, workload), workload["id"]
    if "child" in workload:
        child = compile_path(workload["child"])
        return lambda: child(make())  # the batch is dropped, the child kept
    if "access" in workload:
        read = readers(workload["access"])

        def accessed() -> Any:
            obj = make()
            read(obj)
            return obj

        return accessed
    if wid == "memory.retained.materialised":
        (materialise,) = hooks(ctx, "materialise")
        return lambda: materialise(make())
    if wid == "memory.retained.raw":
        (raw_and_dict,) = hooks(ctx, "raw_and_dict")
        return lambda: raw_and_dict(make())
    return make


def register(workload: dict[str, Any]) -> None:
    metric = workload["metric"]
    threshold = workload.get("threshold", {})
    variants = {k: list(v) for k, v in workload.get("variants", {}).items()}
    if "positions" in workload:
        variants = {"position": list(workload["positions"]), **variants}
    if metric == "remount":  # native-flat: the same read on two inputs, their medians compared
        variants = {"input": [i["id"] for i in workload["inputs"]]}
    extra: dict[str, Any] = {}
    if metric == "sustained":
        extra = {"duration_s": workload["duration_s"], "interval_s": workload["interval_s"]}
    REGISTRY.case(
        workload["id"],
        uses=[i["id"] for i in workload["inputs"]],
        variants=variants,
        kind=KINDS[metric],
        memory=metric in {"parse", "memory"},
        n=N if metric == "memory" else 0,
        meta={
            "gate": {
                "metric": metric,
                "gated": "threshold" in workload,
                "ratio": threshold.get("ratio"),
                "threshold": threshold or None,
                "inputs": workload["inputs"],
            }
        },
        # child workloads: 100k batch decodes per subprocess, ~300 MB each, so run at once
        parallel="child" in workload,
        **extra,
    )(setup_for(workload))


for _workload in SPEC["workload"]:
    register(_workload)

SELFCHECK_BYTES = 100 << 20
SELFCHECK_PAIRS = 3


def selfcheck_reading(sample: Callable[[], float]) -> float:
    """Median of ``SELFCHECK_PAIRS`` fresh empty/full pairs: the estimator's reading of 100 MB.

    Each pair is two fresh interpreters, and the empty one's residual heap after import is not
    fixed: on a CI ubuntu 3.11 runner a pair read +11 MB (10.6%, `shared` equal to 0.4 MB, so
    anonymous memory) twice in a week, while 340 pairs in an idle and a CPU-loaded Linux 3.11
    container stayed within +-0.3 MB. The median of three drops one such pair; the 5% bound stays.
    """
    return sorted(sample() for _ in range(SELFCHECK_PAIRS))[SELFCHECK_PAIRS // 2]


@REGISTRY.case("memory.selfcheck.bytes-100mb", kind="rss", n=1, prime=False)
def selfcheck_bytes(ctx: Ctx) -> Any:
    """The RSS estimator on a known allocation: one retained 100 MB ``bytes`` reads 100 MB.

    The bytes are written (``b"x" * n``): untouched zero pages are not resident and read 0.
    No priming call: an allocator may keep a freed 100 MB block in the footprint of the empty
    process (uv's CPython 3.15 on macOS does), which would cancel the retained one.
    """
    return lambda: b"x" * SELFCHECK_BYTES


GATE_IDS = [w["id"] for w in SPEC["workload"]]


# B-08: the default decode path with a populated registry (plan acceptance: first access with an
# unrelated entry within 2% of the empty registry). Not a gate.toml workload (the spec is frozen):
# the reads of `access.first.update.realistic`, with variants `empty`, `unrelated` (an entry for
# `ReplyParameters`, which no corpus update decodes) and `empty-control` (an A/A run beside them,
# to read the noise). Native only: the adapter's `register_unrelated` hook.
REGISTRY_WORKLOAD = next(w for w in SPEC["workload"] if w["id"] == "access.first.update.realistic")


@REGISTRY.case(
    "registry.access.first.update.realistic",
    uses=[i["id"] for i in REGISTRY_WORKLOAD["inputs"]],
    variants={"registry": ["empty", "unrelated", "empty-control"]},
    kind="fresh",
)
def first_access_with_registry(ctx: Ctx) -> Any:
    (register_unrelated,) = hooks(ctx, "register_unrelated")
    if ctx.variant["registry"] == "unrelated":
        ctx.on_close(register_unrelated())
    return _decoder(ctx, REGISTRY_WORKLOAD), readers(REGISTRY_WORKLOAD["access"])

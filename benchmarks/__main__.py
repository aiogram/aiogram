"""``python -m benchmarks run | compare | report | selfcheck`` (see benchmarks/README.md)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks import memory
from benchmarks.harness import PACKAGE, Settings, load_document
from benchmarks.runner import (
    WORKTREE,
    compare,
    default_out,
    drift,
    report,
    report_drift,
    run,
)

TOLERANCE = 0.05  # the B-02 self-check: 100 MB reads 100 MB +- 5%


def selfcheck(out: Any) -> bool:
    """The memory estimators on known allocations (B-02 acceptance): RSS and ``_alloc_stats``."""
    from benchmarks.cases.gate import SELFCHECK_BYTES, selfcheck_reading
    from benchmarks.runner import LocalSide

    side = LocalSide()
    try:
        side.call("init", settings=asdict(Settings()))
        side.call("prepare", case="memory.selfcheck.bytes-100mb", variant={})
        rss = selfcheck_reading(lambda: side.call("sample"))
        side.call("finish")
    finally:
        side.close()
    readings = {"rss estimator, 100 MB bytes": rss}
    native = getattr(memory.core(), "_alloc_stats_selfcheck", None)
    if native is not None:
        held, _ = native(SELFCHECK_BYTES)
        readings["_alloc_stats, 100 MB Rust Vec"] = held
    else:
        out.write("_alloc_stats: not in this build (make bench builds with alloc-stats)\n")
    ok = native is not None
    for name, value in readings.items():
        ratio = value / SELFCHECK_BYTES
        good = abs(ratio - 1) <= TOLERANCE
        ok = ok and good
        out.write(f"{name:32} {value / 2**20:8.2f} MiB  {ratio:.3f}  {'ok' if good else 'FAIL'}\n")
    return ok


def duration(value: str) -> float:
    """``30`` / ``30s`` / ``5m`` -> seconds."""
    scale = {"s": 1, "m": 60, "h": 3600}.get(value[-1:])
    try:
        seconds = float(value[:-1]) * scale if scale else float(value)
    except ValueError:
        seconds = 0
    if not seconds > 0:
        msg = f"expected a positive duration such as 30, 30s or 5m, got {value!r}"
        raise argparse.ArgumentTypeError(msg)
    return seconds


def jobs(value: str) -> int:
    """``--rss-jobs``: 0 (all at once) or a positive count."""
    count = int(value) if value.isdigit() else -1
    if count < 0:
        msg = f"expected 0 or a positive count, got {value!r}"
        raise argparse.ArgumentTypeError(msg)
    return count


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m benchmarks", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--cases", default="all", help="comma-separated A-04 ids, or 'all'")
    common.add_argument(
        "--out",
        type=Path,
        help="write the result JSON here ('auto': results/b-gate-<date>-<platform>.json)",
    )
    common.add_argument("--gc-on", action="store_true", help="sustained GC-on mode")
    common.add_argument("--duration", type=duration, default=30.0, help="sustained: 30s, 5m, …")
    common.add_argument("--interval", type=duration, default=1.0, help="sustained: sample every")
    common.add_argument(
        "--loop", choices=["auto", "asyncio", "uvloop"], default="auto", help="auto: uvloop if any"
    )
    common.add_argument(
        "--rss-jobs",
        type=jobs,
        default=0,
        help="parallel RSS cases: sample pairs at once (default 0: all; RAM-bound hosts)",
    )
    common.add_argument(
        "--adapter",
        choices=["auto", "aiogram3", "aiogram4"],
        default="auto",
        help="auto: aiogram4 when the side has aiogram._core",
    )

    run_cmd = sub.add_parser("run", parents=[common], help="measure cases in this checkout")
    run_cmd.add_argument(
        "--ref", help="measure this git ref's aiogram instead (the frozen baseline)"
    )
    cmp = sub.add_parser("compare", parents=[common], help="A/B two git refs in one session")
    cmp.add_argument("--base", required=True, help="git ref")
    cmp.add_argument("--head", required=True, help=f"git ref, or {WORKTREE} for this checkout")
    rep = sub.add_parser("report", help="print one result file, or compare two")
    rep.add_argument("files", nargs="+", type=Path)
    rep.add_argument(
        "--baseline",
        type=Path,
        action="append",
        default=[],
        help="frozen baseline file(s): also print the gate.toml drift check of the 3.x side",
    )
    sub.add_parser("selfcheck", help="100 MB through the RSS estimator and _alloc_stats")
    jdg = sub.add_parser("judge", help="the B gate verdict (B-13); writes the RESULT.md block")
    jdg.add_argument(
        "files", nargs="*", type=Path, help="result documents (default: results/b-gate-*.json)"
    )
    jdg.add_argument("--result", type=Path, default=PACKAGE / "b_gate" / "RESULT.md")
    sem = sub.add_parser("semantic", help="run gate.toml's semantic test ids, record outcomes")
    sem.add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.command == "judge":
        from benchmarks import judge  # noqa: PLC0415  imports every gate case

        files = args.files or sorted((PACKAGE / "results").glob("b-gate-*.json"))
        sys.stdout.write(f"verdict: {judge.main(files, args.result, PACKAGE.parent)}\n")
        return
    if args.command == "semantic":
        from benchmarks import judge  # noqa: PLC0415

        doc = judge.run_semantic(PACKAGE.parent)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        sys.stdout.writelines(f"{t['outcome']:8} {t['test']}\n" for t in doc["tests"])
        if any(t["outcome"] != "passed" for t in doc["tests"]):
            raise SystemExit(1)
        return
    if args.command == "selfcheck":
        if not selfcheck(sys.stdout):
            raise SystemExit(1)
        return
    if args.command == "report":
        if len(args.files) > 2:  # noqa: PLR2004  one file, or a pair
            parser.error("report takes one or two files")
        docs = [load_document(f) for f in args.files]
        report(docs, sys.stdout)
        if args.baseline:
            report_drift(drift(docs[0], [load_document(b) for b in args.baseline]), sys.stdout)
        return

    settings = Settings(
        gc=args.gc_on,
        duration_s=args.duration,
        interval_s=args.interval,
        loop=args.loop,
        adapter=args.adapter,
        rss_jobs=args.rss_jobs,
    )
    if args.command == "run":
        doc = run(args.cases, settings, log=sys.stderr, ref=args.ref)
    else:
        doc = compare(args.base, args.head, args.cases, settings, log=sys.stderr)
    if args.out:
        out = default_out(doc) if str(args.out) == "auto" else args.out
        if str(args.out) == "auto" and out.exists():  # same day and platform: keep the first
            out = out.with_name(f"{out.stem}-{doc['created'][11:19].replace(':', '')}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    report([doc], sys.stdout)


if __name__ == "__main__":
    main()

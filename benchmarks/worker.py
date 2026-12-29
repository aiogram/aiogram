"""The measuring side: runs cases in one warm process.

``run`` drives a Worker in-process. ``compare`` starts one worker per side as
``<side python> -I <copy>/benchmarks/worker.py`` and talks JSON lines over stdin/stdout, so the
side's installed aiogram is imported and the repository root never shadows it.

``worker.py --rss <case> <variant-json> <n>`` is the fresh-subprocess RSS probe: it builds the
case, retains ``n`` objects and prints one JSON reading.

Before every sample set, ``prepare`` makes ``Settings.round_trips`` HTTP round-trips through the
side's aiohttp session against a fake Bot API in this process (gate.toml ``[protocol.warmup]``,
01 §5.6 "20 real requests"), then the case's own warm-up calls.
"""

from __future__ import annotations

if __name__ == "__main__":  # started by path with -I: make the copied package importable
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncio
import gc
import inspect
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks import memory
from benchmarks.harness import (
    REGISTRY,
    Case,
    Corpus,
    Ctx,
    Missing,
    NotApplicable,
    Registry,
    Settings,
    calibrate,
    gc_off,
    make_timer,
    process_env,
)

POOL = 1_000  # fresh kind: objects made (untimed) per timed pass
WARMUP_METHODS = ("sendMessage", "getUpdates")
WARMUP_RESPONSES = {
    "sendMessage": "response.sendMessage",
    "getUpdates": "response.getUpdates.100.spike",
}


def new_loop(name: str) -> tuple[str, asyncio.AbstractEventLoop]:
    if name in {"auto", "uvloop"}:
        try:
            import uvloop
        except ImportError:
            if name == "uvloop":
                raise
        else:
            return "uvloop", uvloop.new_event_loop()
    return "asyncio", asyncio.new_event_loop()


def load_adapter(name: str = "auto") -> Any:
    from benchmarks.adapters import load

    return load(name)


class Worker:
    def __init__(self, registry: Registry | None = None, corpus: Corpus | None = None) -> None:
        if registry is None:
            import benchmarks.cases  # noqa: F401  registers every case into REGISTRY

            registry = REGISTRY
        self.registry = registry
        self.corpus = corpus or Corpus()
        self.settings = Settings()
        self.loop_name, self.loop = "asyncio", None
        self.adapter: Any = None
        self.api: tuple[Any, Any, Any] | None = None  # (bot, close server, methods) for warm-up
        self._reset()

    def _reset(self) -> None:
        self.case: Case | None = None
        self.ctx: Ctx | None = None
        self.body: Any = None
        self.timer: Any = None
        self.loops = 0
        self.warmed = False
        self.round_trips = 0
        self.last_rss: dict[str, Any] | None = None
        self.rss_queue: list[tuple[dict[str, Any], dict[str, Any]]] = []
        self.rss_started = 0  # sample pairs started for this case

    # -- protocol operations -------------------------------------------------------------------

    def op_init(self, settings: dict[str, Any]) -> dict[str, Any]:
        self.settings = Settings(**settings)
        self.loop_name, self.loop = new_loop(self.settings.loop)
        asyncio.set_event_loop(self.loop)
        self.adapter = load_adapter(self.settings.adapter)
        env = process_env(self.loop_name, self.corpus)
        env["adapter"] = self.adapter.__name__.rsplit(".", 1)[-1]
        return env

    def op_close(self) -> None:
        if self.api is not None and self.loop is not None:
            bot, close_server, _ = self.api
            self.loop.run_until_complete(bot.session.close())
            self.loop.run_until_complete(close_server())
            self.api = None
        if self.loop is not None:
            self.loop.close()
            asyncio.set_event_loop(None)
            self.loop = None

    def op_cases(self) -> dict[str, list[dict[str, str]]]:
        return {case_id: case.expand() for case_id, case in self.registry.items()}

    def op_prepare(self, case: str, variant: dict[str, str]) -> dict[str, Any]:
        self._reset()
        if case not in self.registry:
            return {"status": "missing"}
        self.case = self.registry[case]
        self.ctx = Ctx(self.corpus, self.adapter, self.loop, variant)
        meta = self.case.meta
        try:
            self.body = self.case.setup(self.ctx)
        except (Missing, NotApplicable) as e:
            status = "missing" if isinstance(e, Missing) else "n/a"
            gate_inputs = meta.get("gate", {}).get("inputs", [])
            fixtures = [{"id": i["id"], "sha256": i["sha256"]} for i in gate_inputs]
            self.case = None
            return {"status": status, "reason": str(e), "fixtures": fixtures, **meta}
        fixtures = [self.ctx.fixtures[i] for i in sorted(self.ctx.fixtures)]
        warmup = self._warm_up()
        common = {"status": "ok", "fixtures": fixtures, "warmup": warmup, **meta}
        if self.case.kind == "rss":  # sampled in fresh subprocesses; warm for tracemalloc only
            for _ in range(self.settings.warmup):
                self.body()
            self.warmed = True
            return {**common, "kind": "rss", "unit": "B", "loops": self.case.n}
        if self.case.kind == "fresh":
            make, read = self.body
            for _ in range(self.settings.warmup):
                self._read_pool(read, [make()])
            self.warmed = True
            return {**common, "kind": "fresh", "unit": "us", "loops": 0}
        self.timer = make_timer(self.body, self.loop)
        self.timer(self.settings.warmup)  # the A-05 "20 calls first" rule
        self.warmed = True
        if self.case.kind == "sustained" or self.settings.gc:
            return {**common, "kind": "sustained", "unit": "us", "loops": 0}
        self.loops = calibrate(self.timer, self.settings.min_sample_s)
        return {**common, "kind": "time", "unit": "us", "loops": self.loops}

    def _warm_up(self) -> dict[str, Any]:
        """``round_trips`` requests through the side's Bot session, alternating the methods."""
        assert self.loop is not None
        if self.api is None:
            responses = {m: self.corpus.bytes(i) for m, i in WARMUP_RESPONSES.items()}
            base_url, close_server = self.loop.run_until_complete(self.adapter.fake_api(responses))
            bot = self.adapter.api_bot(base_url, {})
            requests = [
                self.adapter.build_method(
                    {"method": "sendMessage", "params": {"chat_id": 1, "text": "warm"}}, None
                ),
                self.adapter.build_method({"method": "getUpdates"}, None),
            ]
            self.api = (bot, close_server, requests)
        bot, _, requests = self.api

        async def round_trips() -> None:
            for i in range(self.settings.round_trips):
                await bot(requests[i % len(requests)])
                self.round_trips += 1

        self.loop.run_until_complete(round_trips())
        return {"round_trips": self.round_trips, "methods": list(WARMUP_METHODS)}

    def op_sample(self) -> float:
        assert self.case is not None and self.warmed, "sample before warm-up"
        assert self.round_trips == self.settings.round_trips, "sample before the API warm-up"
        if self.case.kind == "rss":
            return self._rss_sample()
        if self.case.kind == "fresh":
            return gc_off(self._fresh_sample)
        return gc_off(lambda: self.timer(self.loops)) / self.loops * 1e6

    def _read_pool(self, read: Any, pool: list[Any]) -> None:
        """``read`` each object; an async ``read`` (dispatch, B-12) in one loop pass per pool."""
        if not inspect.iscoroutinefunction(read):
            for obj in pool:
                read(obj)
            return

        async def read_all() -> None:
            for obj in pool:
                await read(obj)

        assert self.loop is not None
        self.loop.run_until_complete(read_all())

    def _fresh_sample(self) -> float:
        """µs per ``read(obj)``, one read per freshly made object, pools of POOL made untimed."""
        make, read = self.body
        clock = time.perf_counter
        elapsed, reads = 0.0, 0
        while elapsed < self.settings.min_sample_s:
            pool = [make() for _ in range(POOL)]
            started = clock()
            self._read_pool(read, pool)
            elapsed += clock() - started
            reads += POOL
            del pool
        self.loops = reads
        return elapsed / reads * 1e6

    def op_sustained(self) -> dict[str, Any]:
        """GC on, loop for ``duration_s``: one throughput sample and RSS reading per interval."""
        assert self.case is not None and self.warmed, "sample before warm-up"
        gc.enable()
        duration = self.case.duration_s or self.settings.duration_s
        interval = self.case.interval_s or self.settings.interval_s
        end = time.perf_counter() + duration
        samples, series = [], []
        source = None
        batch = 1  # calls between clock checks: about 1/20 of an interval once known
        while time.perf_counter() < end:
            iterations, started = 0, time.perf_counter()
            while (elapsed := time.perf_counter() - started) < interval:
                self.timer(batch)
                iterations += batch
                if elapsed < interval / 20:
                    batch *= 2
            samples.append(elapsed / iterations * 1e6)
            batch = max(1, iterations // 20)
            reading = memory.rss()
            source = reading["source"]
            series.append(memory.rss_value(reading))
        known = [v for v in series if v is not None]
        drift = (known[-1] - known[0]) / known[0] if len(known) > 1 and known[0] else None
        sustained: dict[str, Any] = {
            "duration_s": duration,
            "interval_s": interval,
            "rss": series,
            "rss_source": source,
            "rss_drift": drift,
        }
        sustained.update(growth_check(series, interval, self.case.meta))
        return {"samples": samples, "sustained": sustained}

    def op_finish(self) -> dict[str, Any]:
        """Per-case extras (tracemalloc, last RSS probe), then the case's cleanups."""
        assert self.case is not None and self.ctx is not None
        extra: dict[str, Any] = {}
        if self.case.memory:
            call = self.body
            if inspect.iscoroutinefunction(self.body):
                call = lambda: self.loop.run_until_complete(self.body())  # noqa: E731
            extra["memory"] = {"tracemalloc": memory.traced(call)}
        if self.last_rss is not None:
            extra["memory"] = {**extra.get("memory", {}), "rss": self.last_rss}
        for cleanup in reversed(self.ctx.cleanups):
            result = cleanup()
            if asyncio.iscoroutine(result):
                self.loop.run_until_complete(result)
        self._reset()
        return extra

    # -- fresh-subprocess RSS ------------------------------------------------------------------

    def _rss_sample(self) -> float:
        """(RSS with n retained objects - RSS with none) / n, each from a fresh subprocess.

        A ``parallel`` case starts every sample's pair at once on its first sample, or
        ``Settings.rss_jobs`` pairs at a time when set (a host without RAM for all of them).
        """
        assert self.case is not None and self.ctx is not None
        if not self.rss_queue:
            left = max(1, self.settings.repeats - self.rss_started)
            pairs = min(self.settings.rss_jobs or left, left) if self.case.parallel else 1
            self.rss_started += pairs
            procs = [self._rss_child(n) for _ in range(pairs) for n in (0, self.case.n)]
            try:
                readings = [self._rss_reading(p) for p in procs]
            finally:  # one probe failed: stop the others, they hold 100k objects each
                for proc in procs:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            self.rss_queue = list(zip(readings[::2], readings[1::2], strict=True))
        base, full = self.rss_queue.pop(0)
        n = self.case.n
        alloc = None
        if full["alloc_stats"] is not None and base["alloc_stats"] is not None:
            alloc = (full["alloc_stats"][0] - base["alloc_stats"][0]) / n
        self.last_rss = {
            "n": n,
            "source": full["source"],
            "empty": base,
            "full": full,
            "alloc_stats_per_object": alloc,
        }
        return per_object(memory.rss_value(full), memory.rss_value(base), n)

    def _rss_child(self, n: int) -> subprocess.Popen[str]:
        assert self.case is not None and self.ctx is not None
        args = [
            sys.executable,
            "-I",
            __file__,
            "--rss",
            self.case.id,
            json.dumps(self.ctx.variant),
        ]
        return subprocess.Popen(
            [*args, str(n), json.dumps(asdict(self.settings))], stdout=subprocess.PIPE, text=True
        )

    @staticmethod
    def _rss_reading(proc: subprocess.Popen[str]) -> dict[str, Any]:
        out, _ = proc.communicate()
        if proc.returncode:
            msg = f"RSS probe exited with {proc.returncode}"
            raise RuntimeError(msg)
        return json.loads(out)  # type: ignore[no-any-return]


def growth_check(
    series: list[int | None], interval_s: float, meta: dict[str, Any]
) -> dict[str, Any]:
    """gate memory.sustained-gc: growth over the last ``window_s``, against ``growth_max``."""
    threshold = (meta.get("gate") or {}).get("threshold") or {}
    if "growth_max" not in threshold:
        return {}
    growth = memory.growth(series, interval_s, threshold["window_s"])
    passed = growth["growth"] is not None and growth["growth"] <= threshold["growth_max"]
    return {**growth, "growth_pass": passed}


def per_object(full: int | None, empty: int | None, n: int) -> float:
    """The R04 estimator: (footprint with n retained - empty footprint) / n; nan if unreadable."""
    if full is None or empty is None:
        return float("nan")
    return (full - empty) / n


def rss_child(case_id: str, variant: dict[str, str], n: int, settings: dict[str, Any]) -> None:
    worker = Worker()
    worker.op_init(settings)
    case = worker.registry[case_id]
    produce = case.setup(Ctx(worker.corpus, worker.adapter, worker.loop, variant))
    if case.prime:
        produce()  # same imports and lazy initialisation in the empty baseline
    retained = [produce() for _ in range(n)]
    gc.collect()
    reading = memory.rss()
    sys.stdout.write(json.dumps(reading) + "\n")
    del retained


def serve() -> None:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # anything a case prints goes to stderr, not into the protocol
    worker = Worker()
    for line in sys.stdin:
        msg = json.loads(line)
        try:
            reply = {"ok": getattr(worker, f"op_{msg['op']}")(**msg.get("args", {}))}
        except Exception as e:  # noqa: BLE001  reported to the driver, which stops the run
            reply = {"error": f"{type(e).__name__}: {e}"}
        out.write(json.dumps(reply) + "\n")
        out.flush()
    worker.op_close()  # stdin closed: the driver is done (closes the warm-up session)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--rss"]:
        rss_child(sys.argv[2], json.loads(sys.argv[3]), int(sys.argv[4]), json.loads(sys.argv[5]))
    else:
        serve()

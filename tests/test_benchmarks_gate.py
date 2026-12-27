"""The B gate side of the benchmark harness (B-02): gate.toml workloads, the 4.0 adapter, the
warm-up, the memory estimator and the run record."""

import argparse
import gc
import importlib.util
import io
import json
import os
import platform
import re
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pydantic
import pytest

ROOT = Path(__file__).parent.parent
if not (ROOT / "benchmarks" / "b_gate" / "gate.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

from benchmarks import __main__ as cli  # noqa: E402
from benchmarks import adapters, memory, runner  # noqa: E402
from benchmarks.adapters import aiogram3, aiogram4  # noqa: E402
from benchmarks.cases import gate  # noqa: E402
from benchmarks.harness import (  # noqa: E402
    REGISTRY,
    Missing,
    NotApplicable,
    Registry,
    Settings,
    compile_path,
    interpreter_tag,
    load_gate,
    platform_key,
    redact_paths,
    rust_env,
    tree_env,
)
from benchmarks.runner import LocalSide, drift, gate_ratio, report, report_drift, run  # noqa: E402
from benchmarks.worker import Worker, growth_check, per_object  # noqa: E402

HOST = {"system": platform.system(), "machine": platform.machine()}
FAST = Settings(warmup=2, min_sample_s=0.005, repeats=3)
SPEC = load_gate()
WORKLOADS = {w["id"]: w for w in SPEC["workload"]}
HAS_CORE = importlib.util.find_spec("aiogram._core") is not None
needs_rss = pytest.mark.skipif(sys.platform == "win32", reason="no RSS reader on Windows")


def local(adapter="auto", registry=None):
    side = LocalSide(Worker(registry=registry))
    side.call("init", settings=asdict(Settings(**{**asdict(FAST), "adapter": adapter})))
    return side


# -- gate.toml -> cases -------------------------------------------------------------------------


@pytest.mark.parametrize("workload", SPEC["workload"], ids=lambda w: w["id"])
def test_every_workload_is_a_case(workload):
    case = REGISTRY[workload["id"]]
    meta = case.meta["gate"]
    assert meta["gated"] is ("threshold" in workload)
    assert meta["inputs"] == workload["inputs"]
    assert meta["ratio"] == workload.get("threshold", {}).get("ratio")
    assert case.kind == gate.KINDS[workload["metric"]]
    assert case.n == (SPEC["memory"]["n"] if workload["metric"] == "memory" else 0)
    assert case.parallel is ("child" in workload)


def test_variants_and_sustained_settings():
    dispatch = REGISTRY["dispatch.routing.52-handlers"]
    assert len(dispatch.expand()) == 8  # 4 positions x FSM on/off
    remount = REGISTRY["remount.flat"]
    assert [v["input"] for v in remount.expand()] == ["update.realistic", "update.text.small"]
    sustained = REGISTRY["memory.sustained-gc"]
    assert (sustained.duration_s, sustained.interval_s) == (600, 10)


def test_gate_selection_is_gate_order():
    available = {case_id: case.expand() for case_id, case in REGISTRY.items()}
    selected = runner.select(available, "gate", set())
    assert list(dict.fromkeys(i for i, _ in selected)) == list(WORKLOADS)
    everything = {i for i, _ in runner.select(available, "all", set())}
    assert set(WORKLOADS) < everything and "update.realistic" in everything


def test_encode_and_remount_bodies(monkeypatch):
    """The workload bodies with stand-in hooks: what B-07 / B-09 plug into."""
    bodies, defaults = [], []

    def encoder(bot_defaults):
        defaults.append(bot_defaults)
        return lambda method: bodies.append(method) or b"{}"

    monkeypatch.setitem(aiogram3.GATE, "encoder", encoder)
    monkeypatch.setattr(
        aiogram4,
        "GATE",
        {"decode_bound": aiogram3._decode_bound, "remount": lambda update: update.model_copy()},
    )
    for adapter, case, variant in (
        ("aiogram3", "encode.request.sendMessage.defaults", {}),
        ("aiogram4", "remount.flat", {"input": "update.text.small"}),
    ):
        side = local(adapter)
        try:
            assert side.call("prepare", case=case, variant=variant)["status"] == "ok"
            assert side.call("sample") > 0
            side.call("finish")
        finally:
            side.close()
    assert type(bodies[0]).__name__ == "SendMessage"
    assert defaults == [
        {"parse_mode": "HTML", "link_preview_is_disabled": True, "protect_content": True}
    ]


def test_native_only_rows_are_measured_against_n_a():
    """remount.flat: the 3.x side is n/a, the native rows still get medians (native-flat)."""
    registry = Registry()

    @registry.case("fake.native-only")
    def setup(ctx):
        if ctx.adapter is aiogram3:
            raise NotApplicable("remount")
        return lambda: None

    sides = {"base": local("aiogram3", registry), "head": local("aiogram4", registry)}
    try:
        results, comparison = runner.measure(sides, [("fake.native-only", {})], FAST)
    finally:
        for side in sides.values():
            side.close()
    base, head = results
    assert base["status"] == "n/a" and "median" not in base
    assert head["status"] == "ok" and len(head["samples"]) == FAST.repeats
    assert comparison == []


# -- missing / n/a ------------------------------------------------------------------------------


def test_native_side_reports_missing_with_fixtures(monkeypatch):
    monkeypatch.setattr(aiogram4, "GATE", {})
    doc = run("gate", FAST, side=LocalSide(Worker()))
    rows = {r["label"]: r for r in doc["results"]}
    for workload in SPEC["workload"]:
        for row in (r for r in rows.values() if r["case"] == workload["id"]):
            assert row["status"] == "missing"
            assert row["gate"]["gated"] is ("threshold" in workload)
            assert row["fixtures"] == [
                {"id": i["id"], "sha256": i["sha256"]} for i in workload["inputs"]
            ]
    out = io.StringIO()
    report([doc], out)
    assert "missing (gated)" in out.getvalue()


def test_a_native_hook_makes_its_workload_run(monkeypatch):
    monkeypatch.setattr(aiogram4, "GATE", {"decode_update": aiogram3.decode_update})
    doc = run("parse.update.text.small,parse.response.sendMessage", FAST, side=LocalSide(Worker()))
    status = {r["case"]: r["status"] for r in doc["results"]}
    assert status == {"parse.update.text.small": "ok", "parse.response.sendMessage": "missing"}
    assert doc["env"]["adapter"] == ("aiogram4" if HAS_CORE else "aiogram3")


def test_native_only_workload_is_not_applicable_on_3x():
    side = local("aiogram3")
    try:
        prep = side.call("prepare", case="remount.flat", variant={"input": "update.realistic"})
    finally:
        side.close()
    assert prep["status"] == "n/a"
    with pytest.raises(AssertionError):
        aiogram3.NOT_APPLICABLE()


DISPATCH_CASES = [
    ("dispatch.routing.52-handlers", {"position": "mid", "fsm": "on"}),
    ("dispatch.routing.52-handlers.routing-keys", {"position": "unhandled", "fsm": "off"}),
    ("dispatch.routing.5routers-30handlers", {"fsm": "on"}),
]


# on this tree the 3.x adapter builds dev-4.x's dispatcher, which warns on the 3.x middleware;
# `compare` runs it on the tag
@pytest.mark.filterwarnings("ignore:AG4072:DeprecationWarning")
@pytest.mark.parametrize("adapter", ["aiogram3", "aiogram4"])
@pytest.mark.parametrize(("case", "variant"), DISPATCH_CASES)
def test_dispatch_cases_run_fresh_and_undo_the_shims(adapter, case, variant):
    if adapter == "aiogram4" and not HAS_CORE:
        pytest.skip("no aiogram._core in this tree")
    raw = (ROOT / "benchmarks/corpus/wire/update.text.small.json").read_bytes()
    side = local(adapter)
    try:
        prep = side.call("prepare", case=case, variant=variant)
        assert (prep["status"], prep["kind"]) == ("ok", "fresh")
        assert side.call("sample") > 0
        side.call("finish")
    finally:
        side.close()
    if adapter == "aiogram4":
        from aiogram._core import views
        from benchmarks.b_gate.dispatch import scratch

        update = aiogram4.GATE["decode_update"](raw)
        assert type(update) is views.Update
        assert not isinstance(update, scratch.load().types.Update)  # pydantic's checks are back


# -- the 3.x side -------------------------------------------------------------------------------

# heavy ones (100k retained objects, 10 min) are checked through their setup only
TIMED = [
    w["id"]
    for w in SPEC["workload"]
    if w["metric"] not in {"memory", "sustained", "dispatch", "remount"}
]


@pytest.mark.parametrize("workload_id", TIMED)
def test_3x_side_runs(workload_id):
    side = local("aiogram3")
    try:
        prep = side.call("prepare", case=workload_id, variant={})
        if workload_id.startswith("encode.") and "encoder" not in aiogram3.GATE:
            assert prep["status"] == "missing"  # this tree has no 3x-09 body; the tag has
            return
        assert prep["status"] == "ok"
        assert prep["warmup"] == {"round_trips": 20, "methods": ["sendMessage", "getUpdates"]}
        assert side.call("sample") > 0
        side.call("finish")
    finally:
        side.close()


@pytest.mark.parametrize(
    "workload_id", [w["id"] for w in SPEC["workload"] if w["metric"] in {"memory", "sustained"}]
)
def test_3x_retained_objects(workload_id):
    side = local("aiogram3")
    try:
        prep = side.call("prepare", case=workload_id, variant={})
        assert prep["status"] == "ok"
        assert side.worker.body() is not None
        side.call("finish")
    finally:
        side.close()


def test_retained_child_is_the_message():
    side = local("aiogram3")
    try:
        side.call("prepare", case="memory.retained.child", variant={})
        child = side.worker.body()
    finally:
        side.close()
    assert type(child).__name__ == "Message"


def test_encode_hook_body():
    method = aiogram3.build_method(
        {"method": "sendMessage", "params": {"chat_id": 1, "text": "x"}}, None
    )

    class Session:
        def _build_json_body(self, bot, method):
            return json.dumps({"text": method.text})

    real = aiogram3.Bot.__init__

    def init(self, *args, **kwargs):
        real(self, *args, **kwargs)
        self.session = Session()

    aiogram3.Bot.__init__ = init
    try:
        assert aiogram3._encoder({"parse_mode": "HTML"})(method) == b'{"text": "x"}'
    finally:
        aiogram3.Bot.__init__ = real


# -- worker protocol ----------------------------------------------------------------------------


def test_sample_requires_the_api_warm_up():
    side = local("aiogram3")
    try:
        side.call("prepare", case="parse.update.text.small", variant={})
        side.worker.round_trips = 0
        with pytest.raises(AssertionError, match="API warm-up"):
            side.call("sample")
    finally:
        side.close()


def test_fresh_kind_times_one_read_per_new_object():
    registry = Registry()
    made = []

    @registry.case("fake.fresh", kind="fresh")
    def setup(ctx):
        return (lambda: made.append(object()) or made[-1]), (lambda obj: obj)

    side = LocalSide(Worker(registry=registry))
    side.call("init", settings=asdict(FAST))
    try:
        assert side.call("prepare", case="fake.fresh", variant={})["kind"] == "fresh"
        assert side.call("sample") > 0
        assert side.worker.loops % 1000 == 0 and len(made) >= side.worker.loops
    finally:
        side.close()


def test_sustained_reports_growth():
    registry = Registry()
    threshold = {"growth_max": 0.05, "window_s": 0.04}
    meta = {"gate": {"threshold": threshold}}

    @registry.case("fake.sustained", kind="sustained", meta=meta, duration_s=0.06, interval_s=0.01)
    def setup(ctx):
        return lambda: None

    doc = run("fake.sustained", FAST, side=LocalSide(Worker(registry=registry)))
    sustained = doc["results"][0]["sustained"]
    assert sustained["duration_s"] == 0.06
    if sys.platform != "win32":
        assert sustained["growth_pass"] is True
        assert {"growth", "monotonic", "readings"} <= sustained.keys()


def test_parallel_rss_samples_start_at_once(monkeypatch):
    side = local("aiogram3")
    worker = side.worker
    launched = []

    class Done:  # a finished probe
        def __init__(self, n):
            self.n = n

        def poll(self):
            return 0

    monkeypatch.setattr(worker, "_rss_child", lambda n: launched.append(n) or Done(n))
    reading = {"source": "statm", "peak": None}
    monkeypatch.setattr(
        worker,
        "_rss_reading",
        lambda p: {**reading, "current": 1000 + 10 * p.n, "alloc_stats": [4 * p.n, 0]},
    )
    try:
        side.call("prepare", case="memory.retained.child", variant={})
        worker.case.n = 10
        assert side.call("sample") == 10
        assert launched == [0, 10] * FAST.repeats  # every pair at the first sample
        assert side.call("sample") == 10
        assert len(launched) == 2 * FAST.repeats
        assert worker.last_rss["alloc_stats_per_object"] == 4
        # --rss-jobs 2: pairs start two at a time, never more than `repeats` in all
        worker.settings.rss_jobs = 2
        side.call("finish")
        launched.clear()
        side.call("prepare", case="memory.retained.child", variant={})
        worker.case.n = 10
        side.call("sample")
        assert launched == [0, 10] * 2
        for _ in range(FAST.repeats - 1):
            side.call("sample")
        assert launched == [0, 10] * FAST.repeats
    finally:
        worker.rss_queue = []
        side.close()


@needs_rss
def test_rss_probe_child_failure_is_raised():
    proc = Worker._rss_child.__get__(type("W", (), {"case": None, "ctx": None}))
    with pytest.raises(AssertionError):
        proc(0)

    class Failed:
        returncode = 3

        def communicate(self):
            return "", None

    with pytest.raises(RuntimeError, match="exited with 3"):
        Worker._rss_reading(Failed())


# -- memory estimator ---------------------------------------------------------------------------


@needs_rss
@pytest.mark.skipif(
    tuple(int(v) for v in pydantic.VERSION.split(".")[:2]) < (2, 11),
    # `import aiogram` alone is ~500 MB RSS below pydantic 2.11 (~175 MB on 2.14), with a larger transient
    # peak; two fresh children then differ by +-6.5 MB of anonymous memory, more than the 5% tolerance. The
    # gate runs on the locked set; seen on the lowest-direct-deps CI job (pydantic 2.8).
    reason="pydantic < 2.11: the ~500 MB import baseline makes the 100 MB difference noisy",
)
def test_rss_estimator_reads_a_known_allocation():
    """The B-02 self-check: a retained 100 MB of written bytes reads 100 MB +- 5%."""
    side = local("aiogram3")
    try:
        side.call("prepare", case="memory.selfcheck.bytes-100mb", variant={})
        per_object_bytes = gate.selfcheck_reading(lambda: side.call("sample"))
        extra = side.call("finish")
    finally:
        side.close()
    rss = extra["memory"]["rss"]
    assert per_object_bytes == pytest.approx(gate.SELFCHECK_BYTES, rel=0.05), (
        rss["empty"],
        rss["full"],
    )
    assert extra["memory"]["rss"]["source"] in {"statm", "phys_footprint"}


def test_selfcheck_command(monkeypatch):
    out = io.StringIO()
    native = memory.core() is not None and hasattr(memory.core(), "_alloc_stats_selfcheck")
    if sys.platform == "win32":
        pytest.skip("no RSS reader on Windows")
    assert cli.selfcheck(out) is native
    assert "rss estimator" in out.getvalue()
    if native:
        cli.main(["selfcheck"])  # exits 0
    monkeypatch.setattr(memory, "core", lambda: None)
    out = io.StringIO()
    assert cli.selfcheck(out) is False
    assert "not in this build" in out.getvalue()
    with pytest.raises(SystemExit):
        cli.main(["selfcheck"])


def test_alloc_stats_selfcheck_reads_a_rust_vec():
    core = memory.core()
    check = getattr(core, "_alloc_stats_selfcheck", None)
    if check is None:
        pytest.skip("aiogram._core is not an alloc-stats build (make bench)")
    held, after = check(gate.SELFCHECK_BYTES)
    assert held == pytest.approx(gate.SELFCHECK_BYTES, rel=0.05)
    assert abs(after) < gate.SELFCHECK_BYTES * 0.05
    live, peak = memory.alloc_stats()
    assert peak >= gate.SELFCHECK_BYTES > live


def test_alloc_stats_absent(monkeypatch):
    def no_module(name):
        raise ImportError(name)

    monkeypatch.setattr(memory.importlib, "import_module", no_module)
    assert memory.core() is None
    assert memory.alloc_stats() is None


def test_per_object_arithmetic():
    assert per_object(1_100, 100, 10) == 100
    assert per_object(500, None, 5) != per_object(500, None, 5)  # nan: no empty reading
    assert per_object(None, 100, 5) != per_object(None, 100, 5)


def test_growth_slope():
    steady = [100 + i for i in range(31)]  # +1 per reading, 30 steps over the window
    result = memory.growth(steady, 10, 300)
    assert result["growth"] == pytest.approx(0.30)
    assert result["monotonic"] is True and result["readings"] == 31
    # one spike at the end moves the slope, not the end-to-start difference
    spike = [100] * 30 + [130]
    assert memory.growth(spike, 10, 300)["growth"] < 0.30 / 2
    assert memory.growth(spike[:-1] + [99], 10, 300)["monotonic"] is False
    # only the last window counts
    assert memory.growth([1] * 10 + [100] * 31, 10, 300)["growth"] == 0
    assert memory.growth([None, 5], 10, 300)["growth"] is None
    assert memory.growth([0, 5], 10, 300)["growth"] is None


def test_growth_check():
    meta = {"gate": {"threshold": {"growth_max": 0.05, "window_s": 300}}}
    assert growth_check([100] * 31, 10, meta)["growth_pass"] is True
    assert growth_check([100 + i for i in range(31)], 10, meta)["growth_pass"] is False
    assert growth_check([None], 10, meta)["growth_pass"] is False
    assert growth_check([100], 10, {}) == {}


def test_rss_reading_sources(monkeypatch):
    reading = memory.rss()
    if sys.platform == "darwin":
        assert reading["source"] == "phys_footprint"
    elif sys.platform.startswith("linux"):
        assert reading["source"] == "statm"
    assert "alloc_stats" in reading
    if sys.platform == "darwin":
        monkeypatch.setattr(memory, "phys_footprint", lambda: None)
        assert memory.rss()["source"] == "ru_maxrss"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS reader")
def test_phys_footprint_failures(monkeypatch):
    assert memory.phys_footprint() > 0

    def no_lib(path):
        raise OSError(path)

    monkeypatch.setattr(memory.ctypes, "CDLL", no_lib)
    assert memory.phys_footprint() is None

    class Lib:
        @staticmethod
        def proc_pid_rusage(*args):
            return -1

    monkeypatch.setattr(memory.ctypes, "CDLL", lambda path: Lib)
    assert memory.phys_footprint() is None


# -- adapters, run record, report ---------------------------------------------------------------


def test_adapter_selection(monkeypatch):
    assert adapters.load("aiogram3") is aiogram3
    assert adapters.load() is (aiogram4 if HAS_CORE else aiogram3)
    monkeypatch.setattr(adapters.importlib.util, "find_spec", lambda name: None)
    assert adapters.load() is aiogram3
    monkeypatch.setattr(adapters.importlib.util, "find_spec", lambda name: object())
    assert adapters.load() is aiogram4
    assert aiogram4.decode_update is aiogram3.decode_update  # A-05 cases keep the 3.x API


def test_compile_path():
    class Node:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    obj = Node(message=Node(entities=[Node(type="bold")], text="x"))
    assert compile_path("message.entities[0].type")(obj) == "bold"
    assert compile_path("message.text")(obj) == "x"
    assert compile_path("result[1]")(Node(result=[1, 2])) == 2


def test_run_record():
    env = tree_env(ROOT)
    assert len(env["cargo_lock_sha256"]) == 64
    assert {"rustc", "maturin_at_run"} <= env.keys()
    assert rust_env(ROOT / "benchmarks") == {}
    doc = run("parse.update.text.small", FAST, side=LocalSide(Worker()))
    extra = doc["env"]["extra"]
    if HAS_CORE:
        assert {"pyo3_version", "profile", "lto", "target"} <= extra["core"].keys()
        assert isinstance(extra["alloc_stats"], bool)
        assert isinstance(extra["flags_at_run"], dict)
    assert str(Path.home()) not in json.dumps(doc)


def test_run_record_without_core(monkeypatch):
    monkeypatch.setattr(memory, "core", lambda: None)
    from benchmarks.harness import native_env

    assert native_env() == {"core": None}


def _env(system="Darwin", machine="arm64", version="3.13.2", free_threaded=False):
    return {
        "os": {"system": system, "machine": machine},
        "python": {
            "version": version,
            "implementation": "CPython",
            "free_threaded": free_threaded,
        },
    }


def test_platform_and_interpreter_names():
    assert platform_key(_env()) == "macos-arm64"
    assert platform_key(_env("Linux", "x86_64")) == "linux-x86_64"
    assert platform_key(_env("Linux", "aarch64")) == "linux-arm64"
    assert interpreter_tag(_env(version="3.14.0", free_threaded=True)) == "cp314t"
    pypy = _env()
    pypy["python"]["implementation"] = "PyPy"
    assert interpreter_tag(pypy) == "pypy313"


def test_result_names():
    doc = {"kind": "run", "created": "2026-11-29T10:00:00+00:00", "env": _env("Linux", "x86_64")}
    assert runner.default_out(doc).name == "b-gate-2026-11-29-linux-x86_64.json"
    assert runner.baseline_name(doc) == "b-gate-baseline-linux-x86_64-cp313.json"
    compare_doc = {**doc, "kind": "compare", "env": {"head": _env()}}
    assert runner.default_out(compare_doc).name == "b-gate-2026-11-29-macos-arm64.json"


def test_redact_paths():
    repo = Path("/r/repo")
    home = str(Path.home())
    sep = os.sep  # result paths come from the OS, so `\\` on Windows
    value = {"a": [f"{repo}{sep}.benchmarks{sep}python", f"{home}{sep}py"], "n": 1}
    assert redact_paths(value, repo) == {"a": [f".benchmarks{sep}python", f"~{sep}py"], "n": 1}
    assert redact_paths(f"{home}2{sep}x", repo) == f"{home}2{sep}x"  # whole components only


def test_redact_paths_root_home(monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: Path("/"))
    assert redact_paths("/usr/bin/python", Path("/r")) == "/usr/bin/python"


def test_failed_parallel_probe_stops_the_others(monkeypatch):
    side = local("aiogram3")
    worker = side.worker

    class Proc:
        def __init__(self, n):
            self.n, self.killed = n, False

        def poll(self):
            return -9 if self.killed else None

        def kill(self):
            self.killed = True

        def wait(self):
            return -9

    procs = []
    monkeypatch.setattr(worker, "_rss_child", lambda n: procs.append(Proc(n)) or procs[-1])

    def reading(proc):
        raise RuntimeError("RSS probe exited with 1")

    monkeypatch.setattr(worker, "_rss_reading", reading)
    try:
        side.call("prepare", case="memory.retained.child", variant={})
        with pytest.raises(RuntimeError):
            side.call("sample")
    finally:
        side.close()
    assert len(procs) == 2 * FAST.repeats
    assert all(p.killed for p in procs)


def _gate_row(label, median, side=None, ratio="speedup"):
    row = {"label": label, "status": "ok", "median": median, "gate": {"ratio": ratio}}
    return {**row, "side": side} if side else row


def test_drift():
    frozen = {"env": _env(), "results": [_gate_row("parse.x", 100.0), _gate_row("parse.z", 0.0)]}
    base = {"kind": "run", "env": _env(), "results": [_gate_row("parse.x", 105.0)]}
    assert drift(base, [frozen], 0.10)["status"] == "ok"
    off = {"kind": "run", "env": _env(), "results": [_gate_row("parse.x", 120.0)]}
    result = drift(off, [frozen], 0.10)
    assert result["status"] == "invalid"
    assert result["rows"][0]["deviation"] == pytest.approx(0.2)
    compare_doc = {
        "kind": "compare",
        "env": {"base": _env("Linux", "x86_64"), "head": _env("Linux", "x86_64")},
        "results": [_gate_row("parse.x", 100.0, "base"), _gate_row("parse.x", 1.0, "head")],
    }
    assert drift(compare_doc, [frozen])["status"] == "no-baseline"
    out = io.StringIO()
    report_drift(result, out)
    assert "invalid" in out.getvalue() and "OFF" in out.getvalue()
    missing = {"kind": "run", "env": _env(), "results": [{"label": "parse.z", "gate": {}}]}
    unchecked = drift(missing, [frozen])
    assert (unchecked["status"], unchecked["rows"]) == ("unchecked", [])
    assert unchecked["unchecked"] == ["parse.x"]
    out = io.StringIO()
    report_drift(unchecked, out)
    assert "parse.x" in out.getvalue() and "not measured" in out.getvalue()


def test_gate_ratio():
    base, head = _gate_row("a", 30.0), _gate_row("a", 10.0)
    assert gate_ratio(base, head) == "speedup 3.00x"
    assert gate_ratio(base, _gate_row("a", 60.0, ratio="slowdown")) == "slowdown 2.00x"
    assert gate_ratio(base, {"median": 1.0}) == ""
    assert gate_ratio({"median": 0.0}, head) == ""


def test_cli_rss_jobs_is_zero_or_a_positive_count():
    assert cli.jobs("0") == 0
    assert cli.jobs("2") == 2
    for bad in ("-1", "two", ""):
        with pytest.raises(argparse.ArgumentTypeError, match="0 or a positive count"):
            cli.jobs(bad)


def test_cli_report_with_baseline(tmp_path, capsys):
    frozen = {"schema": 1, "kind": "run", "env": _env(), "results": [_gate_row("parse.x", 100.0)]}
    doc = {
        **frozen,
        "results": [{**_gate_row("parse.x", 101.0), "unit": "us", "iqr": 0, "p5": 0, "p95": 0}],
    }
    (tmp_path / "f.json").write_text(json.dumps(frozen))
    (tmp_path / "d.json").write_text(json.dumps(doc))
    cli.main(["report", str(tmp_path / "d.json"), "--baseline", str(tmp_path / "f.json")])
    assert "drift vs frozen baseline (macos-arm64, cp313): ok" in capsys.readouterr().out


def test_cli_run_out_auto_and_ref(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "PACKAGE", tmp_path)
    monkeypatch.setattr(
        runner, "resolve", lambda ref: (sys.executable, {"ref": ref, "git": {"commit": "x"}})
    )
    monkeypatch.setattr(runner, "copy_harness", lambda dest: ROOT)
    today = datetime.now(UTC).isoformat()
    earlier = runner.default_out({"kind": "run", "created": today, "env": _env(**HOST)})
    earlier.parent.mkdir(parents=True)
    earlier.write_text("{}")  # a run of the same day and platform is kept
    cli.main(
        ["run", "--cases", "parse.update.text.small", "--ref", "v4-baseline/x", "--out", "auto"]
    )
    (written,) = set((tmp_path / "results").glob("b-gate-*.json")) - {earlier}
    assert earlier.read_text() == "{}"
    doc = json.loads(written.read_text())
    assert doc["env"]["ref"] == "v4-baseline/x"
    assert len(doc["env"]["harness"]["git"]["commit"]) == 40
    if hasattr(os, "getloadavg"):
        assert len(doc["host_load"]["start"]) == len(doc["host_load"]["end"]) == 3
    assert doc["settings"]["adapter"] == "auto"


# -- B-05: the native hooks -------------------------------------------------------------------


B05_RUNS = [
    "parse.update.realistic",
    "parse.response.getUpdates.100.spike",
    "access.first.update.realistic",
    "access.first.update.text.small",
    "access.warm.update.realistic",
    "access.warm.update.text.small",
    "access.filter.magic",
]


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
@pytest.mark.parametrize("case", B05_RUNS)
def test_b05_hooks_run_their_workloads(case):
    side = local("aiogram4")
    try:
        assert side.call("prepare", case=case, variant={})["status"] == "ok"
        assert side.call("sample") > 0
        side.call("finish")
    finally:
        side.close()


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
def test_b05_hooks():
    raw = (ROOT / "benchmarks/corpus/wire/update.realistic.json").read_bytes()
    update = aiogram4.GATE["decode_update"](raw)
    assert aiogram4.GATE["materialise"](update) is update
    # the walk went down the tree: the message and its children hold their cached children
    message = update.message
    # type + date, chat, from_user, reply_to_message, quote, photo, caption, its entities, markup
    assert len(gc.get_referents(message)) == 10
    assert len(gc.get_referents(message.caption_entities[0])) >= 1
    assert len(gc.get_referents(message.reply_markup.inline_keyboard[0][0])) > 1
    kept, tree = aiogram4.GATE["raw_and_dict"](update)
    assert kept is update
    assert tree == json.loads(raw)
    assert aiogram4.GATE["text_eq_resolver"]("x")(update) is False
    body = (ROOT / "benchmarks/corpus/wire/response.getUpdates.100.spike.json").read_text()
    batch = aiogram4.GATE["response_decoder"]("getUpdates", 200)(body)
    assert (
        batch.result[0].message.chat.id == json.loads(body)["result"][0]["message"]["chat"]["id"]
    )
    with pytest.raises(Missing, match="sendMessage 400 is D-02"):
        aiogram4.GATE["response_decoder"]("sendMessage", 400)
    with pytest.raises(Missing, match="getMe is not in the spike set"):
        aiogram4.GATE["response_decoder"]("getMe", 200)


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
def test_b09_hooks():
    body = (ROOT / "benchmarks/corpus/wire/response.sendMessage.json").read_text()
    message = aiogram4.GATE["response_decoder"]("sendMessage", 200)(body)
    assert message.text == json.loads(body)["result"]["text"]
    assert message.bot is aiogram4._BOTS[0]
    request = {"method": "sendMessage", "params": {"chat_id": 1, "text": "x"}}
    method = aiogram4.GATE["build_method"](request, lambda name: b"")
    encode = aiogram4.GATE["encoder"]({"parse_mode": "HTML"})
    assert json.loads(encode(method)) == {"chat_id": 1, "text": "x", "parse_mode": "HTML"}
    with pytest.raises(Missing, match="sendPhoto is not in the spike set"):
        aiogram4.GATE["build_method"]({"method": "sendPhoto"}, lambda name: b"")
    side = local("aiogram4")
    try:
        for case in ("encode.request.sendMessage.defaults", "parse.response.sendMessage"):
            assert side.call("prepare", case=case, variant={})["status"] == "ok"
            assert side.call("sample") > 0
            side.call("finish")
    finally:
        side.close()


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
def test_materialise_skips_the_ext_getters():
    # B-10: `html_text` / `full_name` are computed, so the `materialise` workload reads fields only
    fragments = (ROOT / "crates/aiogram-core/src/views/types").glob("*_ext.pyi")
    props = {
        name
        for path in fragments
        for name in re.findall(r"@property\n\s+def (\w+)", path.read_text(encoding="utf-8"))
    }
    assert props == aiogram4.DERIVED
    update = {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "date": 0,
            "chat": {"id": 1, "type": "private"},
            "text": "x",
            "entities": [{"type": "bold", "offset": -1, "length": 1}],
        },
    }
    view = aiogram4.GATE["decode_update"](json.dumps(update).encode())
    with pytest.raises(ValueError, match="negative"):
        view.message.html_text
    assert aiogram4.GATE["materialise"](view) is view


B06_RUNS = ["serialise.to_json", "serialise.to_dict", "serialise.pickle"]


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
@pytest.mark.parametrize("case", B06_RUNS)
def test_b06_hooks_run_their_workloads(case):
    side = local("aiogram4")
    try:
        assert side.call("prepare", case=case, variant={})["status"] == "ok"
        assert side.call("sample") > 0
        side.call("finish")
    finally:
        side.close()


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
def test_b06_hooks():
    raw = (ROOT / "benchmarks/corpus/wire/update.realistic.json").read_bytes()
    update = aiogram4.GATE["decode_update"](raw)
    assert json.loads(aiogram4.GATE["to_json"](update)) == aiogram4.GATE["to_dict"](update)
    assert aiogram4.GATE["pickle_round_trip"](update) == update
    built = aiogram4.GATE["construct"](json.loads(raw))
    assert built == update
    assert aiogram3.GATE["construct"](json.loads(raw)).update_id == update.update_id


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
@pytest.mark.parametrize("variant", ["update.realistic", "update.text.small"])
def test_b07_remount_runs_and_shortcut_waits_for_b09(variant):
    side = local("aiogram4")
    try:
        assert (
            side.call("prepare", case="remount.flat", variant={"input": variant})["status"] == "ok"
        )
        assert side.call("sample") > 0
        side.call("finish")
        # `decode_bound` is there; until B-09 adds `message.answer` the shortcut is `missing`, not
        # an error that stops the run
        prep = side.call("prepare", case="shortcut.answer", variant={})
        has_answer = hasattr(importlib.import_module("aiogram._core.views").Message, "answer")
        assert prep["status"] == ("ok" if has_answer else "missing")
    finally:
        side.close()


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
def test_b07_hooks():
    raw = (ROOT / "benchmarks/corpus/wire/update.realistic.json").read_bytes()
    update = aiogram4.GATE["decode_bound"](raw)
    remounted = aiogram4.GATE["remount"](update)
    assert remounted is not update  # a second bot: never the same-bot no-op
    assert remounted.message.chat.bot is remounted.bot is not update.bot
    assert update.message.chat.bot is update.bot is not None
    assert remounted == update


def test_report_warns_about_a_debug_core():
    run_doc = {
        "kind": "run",
        "env": {**_env(), "extra": {"core": {"profile": "debug"}}},
        "results": [],
    }
    out = io.StringIO()
    report([run_doc], out)
    assert "warning: run: aiogram._core is a debug build" in out.getvalue()
    compare = {
        "kind": "compare",
        "env": {"base": {**_env(), "extra": {"core": None}}, "head": run_doc["env"]},
        "results": [],
    }
    out = io.StringIO()
    report([compare], out)
    assert out.getvalue().count("warning:") == 1
    assert "warning: head:" in out.getvalue()
    out = io.StringIO()
    report([{**run_doc, "env": _env()}], out)
    assert "warning" not in out.getvalue()


B08_CASES = [
    ("subclass.instantiate", {}),
    *(
        ("registry.access.first.update.realistic", {"registry": v})
        for v in ("empty", "unrelated", "empty-control")
    ),
]


@pytest.mark.skipif(not HAS_CORE, reason="no aiogram._core in this tree")
@pytest.mark.parametrize(("case", "variant"), B08_CASES)
def test_b08_cases_run_and_leave_the_registry_empty(case, variant):
    import warnings

    from aiogram._core import registry, views

    raw = (ROOT / "benchmarks/corpus/wire/update.realistic.json").read_bytes()
    side = local("aiogram4")
    try:
        assert side.call("prepare", case=case, variant=variant)["status"] == "ok"
        if case == "subclass.instantiate":
            assert type(aiogram4.GATE["decode_update"](raw)).__name__ == "_SubUpdate"
        assert side.call("sample") > 0
        side.call("finish")
    finally:
        side.close()
    assert type(aiogram4.GATE["decode_update"](raw)) is views.Update

    class Probe(views.ReplyParameters):
        pass

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # an entry left behind would warn on replacement
        registry.register(views.ReplyParameters, Probe)
        registry.register(views.ReplyParameters, views.ReplyParameters)


def test_registry_case_is_native_only():
    side = local("aiogram3")
    try:
        prep = side.call(
            "prepare", case="registry.access.first.update.realistic", variant={"registry": "empty"}
        )
    finally:
        side.close()
    assert prep["status"] == "missing"

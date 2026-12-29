"""The B gate judge (B-13): every gate.toml rule on synthetic result documents."""

import copy
import json
import re
import subprocess
from dataclasses import asdict
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
if not (ROOT / "benchmarks" / "b_gate" / "gate.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

from benchmarks import __main__ as cli  # noqa: E402
from benchmarks import judge  # noqa: E402
from benchmarks.harness import Settings, load_gate  # noqa: E402

SPEC = load_gate()
WORKLOADS = {w["id"]: w for w in SPEC["workload"]}
GATED = [w for w in SPEC["workload"] if "threshold" in w]
KEYS = {
    ("macos-arm64", "cp313"): ("Darwin", "arm64", "3.13.7"),
    ("macos-arm64", "cp314"): ("Darwin", "arm64", "3.14.2"),
    ("linux-x86_64", "cp313"): ("Linux", "x86_64", "3.13.11"),
    ("linux-x86_64", "cp314"): ("Linux", "x86_64", "3.14.2"),
}
# a passing native / 3.x median ratio per rule
PASSING = {"speedup": 0.2, "slowdown": 1.1, "no-slower": 0.98, None: 0.5}


def env(key, side="base", free_threaded=False, gil=True):
    system, machine, version = KEYS[key]
    native = side == "head"
    return {
        "python": {
            "version": version,
            "implementation": "CPython",
            "free_threaded": free_threaded,
            "gil_enabled": gil,
        },
        "os": {"system": system, "machine": machine},
        "cpu": {"model": "CPU X"},
        "loop": {"name": "uvloop"},
        "ref": "WORKTREE" if native else SPEC["baseline"]["tag"],
        "git": {"commit": "f" * 40 if native else SPEC["baseline"]["commit"], "dirty": False},
        "adapter": "aiogram4" if native else "aiogram3",
        "extra": (
            {"core": {"profile": "release", "pyo3_version": "0.30.1"}, "alloc_stats": True}
            if native
            else {"core": None}
        ),
    }


def row(label, median, side=None, status="ok", unit="us"):
    workload = WORKLOADS[label.split("[")[0]]
    out = {
        "label": label,
        "status": status,
        "gate": {"threshold": workload.get("threshold"), "inputs": workload["inputs"]},
    }
    if side:
        out["side"] = side
    if status == "ok":
        samples = [median] * 7
        if "duration_s" in workload:  # one throughput sample per interval, not per repeat
            samples = [median] * 57
            out["sustained"] = {"duration_s": workload["duration_s"], "growth": 0.01}
        out.update(unit=unit, median=median, p5=median, p95=median, samples=samples)
    return out


def labels(workload):
    return judge._labels(workload["id"])


def frozen(key, base=100.0, only=None, name=None):
    rows = [
        row(label, base)
        for w in GATED
        if w["threshold"].get("ratio") != "native-flat" and (only is None or w["id"] in only)
        for label in labels(w)
    ]
    plat, interp = key
    return {
        "kind": "run",
        "created": "2026-12-01T00:00:00+00:00",
        "settings": asdict(Settings()),
        "env": env(key),
        "results": rows,
        "_file": name or f"b-gate-baseline-{plat}-{interp}.json",
    }


def compare(key, created="2026-12-10T00:00:00+00:00", base=100.0, ratios=None, only=None):
    """A compare document with every gated row (or ``only`` these workloads), passing by default."""
    ratios = ratios or {}
    results, comparison = [], []
    for w in GATED:
        if only is not None and w["id"] not in only:
            continue
        rule = w["threshold"].get("ratio")
        for label in labels(w):
            ratio = ratios.get(label, ratios.get(w["id"], PASSING.get(rule, 0.5)))
            if rule == "native-flat":
                head_median = 10.0 * ratios.get(label, 1.0)
                results += [row(label, 0, "base", status="n/a"), row(label, head_median, "head")]
                continue
            results += [row(label, base, "base"), row(label, base * ratio, "head")]
            comparison.append(
                {
                    "case": w["id"],
                    "label": label,
                    "delta_median": ratio - 1,
                    "ci95": [ratio - 1.01, ratio - 0.99],
                }
            )
    plat, interp = key
    return {
        "kind": "compare",
        "created": created,
        "settings": asdict(Settings()),
        "env": {"base": env(key), "head": env(key, "head")},
        "results": results,
        "comparison": comparison,
        "_file": f"b-gate-{created[:10]}-{plat}-{interp}-{created[11:13]}.json",
    }


def semantic(key, outcome="passed", free_threaded=False, gil=True, interp=None):
    plat = key[0]
    e = env((plat, "cp313"), "head", free_threaded=free_threaded, gil=gil)
    e["python"]["version"] = {"cp311": "3.11.14", "cp314t": "3.14.10"}[interp]
    return {
        "kind": "semantic",
        "created": "2026-12-10T00:00:00+00:00",
        "env": e,
        "tests": [{"test": s["test"], "outcome": outcome} for s in SPEC["semantic"]],
        "_file": f"semantic-{plat}-{interp}.json",
    }


def complete_docs():
    docs = {"frozen": [], "compare": [], "semantic": [], "cost": []}
    for key in KEYS:
        docs["frozen"].append(frozen(key))
        docs["compare"].append(compare(key))
    for plat in {k[0] for k in KEYS}:
        docs["semantic"].append(semantic((plat, ""), interp="cp311"))
        docs["semantic"].append(
            semantic((plat, ""), free_threaded=True, gil=False, interp="cp314t")
        )
    return docs


def items_of(docs, key=("macos-arm64", "cp313")):
    items = judge.judge(SPEC, docs)
    return {(i.label, i.rule): i for i in items if (i.platform, i.interpreter) == key}, items


def test_complete_passing_data_is_go():
    docs = complete_docs()
    items = judge.judge(SPEC, docs)
    assert judge.verdict(items) == "GO", [
        (i.label, i.status, i.reason) for i in items if i.status != "pass"
    ]
    per_key = 12 + 9 + 2 * 2 + 1  # parse, access, memory, sustained; dispatch; encode; remount
    assert len(items) == 4 * per_key + 2 * 2 * len(SPEC["semantic"])


def test_ratio_rules_and_thresholds():
    docs = complete_docs()
    key = ("macos-arm64", "cp313")
    docs["compare"][0] = compare(
        key,
        ratios={
            "parse.update.realistic": 1 / 2.9,  # speedup 2.9 < 3
            "access.warm.update.realistic": 1.61,  # slowdown > 1.6
            "access.first.update.realistic": 2.0,  # slowdown == 2.0 passes
            "memory.retained.child": 0.25,  # speedup 4.0 passes
            "encode.request.sendMessage.plain": 1.0204,  # median > 1.02, printed with 4 digits
            "remount.flat[input=update.realistic]": 1.26,  # 12.6 / 10 > 1.25
        },
    )
    items, all_items = items_of(docs)
    assert items[("parse.update.realistic", "speedup")].status == "fail"
    assert items[("parse.update.realistic", "speedup")].value == pytest.approx(2.9)
    assert items[("access.warm.update.realistic", "slowdown")].status == "fail"
    assert items[("access.first.update.realistic", "slowdown")].status == "pass"
    assert items[("memory.retained.child", "speedup")].status == "pass"
    assert items[("encode.request.sendMessage.plain", "no-slower median")].status == "fail"
    assert items[("remount.flat", "native-flat")].status == "fail"
    assert judge.verdict(all_items) == "NO-GO"
    text = judge.render(SPEC, all_items, docs, "abc1234")
    assert "1.0204" in text and "**Verdict: NO-GO**" in text


def test_no_slower_cells_and_median():
    docs = complete_docs()
    key = ("macos-arm64", "cp313")
    wid = "dispatch.routing.52-handlers"
    cell = f"{wid}[position=first,fsm=on]"
    doc = compare(key, ratios={wid: 1.0, cell: 1.045})
    items, _ = items_of({**docs, "compare": [doc]})
    assert items[(cell, "no-slower cell")].value == pytest.approx(1.055)
    assert items[(cell, "no-slower cell")].status == "fail"  # CI upper 1.055 > 1.05
    assert items[(wid, "no-slower median")].status == "pass"  # median of 1.0 x7, 1.045
    # the median bound is 1.02 (D125): 1.015 passes, 1.025 fails
    doc = compare(key, ratios={wid: 1.015})
    items, _ = items_of({**docs, "compare": [doc]})
    assert items[(wid, "no-slower median")].status == "pass"
    doc = compare(key, ratios={wid: 1.025})
    items, _ = items_of({**docs, "compare": [doc]})
    assert items[(cell, "no-slower cell")].status == "pass"
    assert items[(wid, "no-slower median")].status == "fail"
    # a cell with no CI is invalid, and the median waits for it
    doc["comparison"] = [c for c in doc["comparison"] if c["label"] != cell]
    items, _ = items_of({**docs, "compare": [doc]})
    assert items[(cell, "no-slower cell")].status == "invalid"
    assert items[(wid, "no-slower median")].status == "incomplete"


def test_sustained_growth():
    docs = complete_docs()
    doc = docs["compare"][0]
    head = next(
        r for r in doc["results"] if r["label"] == "memory.sustained-gc" and r["side"] == "head"
    )
    head["sustained"]["growth"] = 0.06
    items, _ = items_of(docs)
    assert items[("memory.sustained-gc", "growth")].status == "fail"
    head["sustained"]["growth"] = None
    items, _ = items_of(docs)
    assert items[("memory.sustained-gc", "growth")].status == "invalid"


def test_native_missing_fails_and_fixes_no_go_with_incomplete_data():
    docs = complete_docs()
    docs["compare"] = [docs["compare"][0]]  # the other platforms are not measured yet
    head = next(
        r
        for r in docs["compare"][0]["results"]
        if r["label"] == "parse.update.text.small" and r["side"] == "head"
    )
    head.clear()
    head.update(row("parse.update.text.small", 0, "head", status="missing"))
    # what `measure` writes next to it: the 3.x side ran alone, so it is unpaired, unmeasured
    base = _set(docs["compare"][0], "parse.update.text.small", "base")
    base.clear()
    base.update(row("parse.update.text.small", 0, "base", status="unpaired"))
    items, all_items = items_of(docs)
    assert items[("parse.update.text.small", "speedup")].status == "fail"
    assert judge.verdict(all_items) == "NO-GO"
    assert any(i.status == "incomplete" for i in all_items)
    base["status"] = "missing"  # neither side ran: nothing to judge
    items, _ = items_of(docs)
    assert "3.x side missing" in items[("parse.update.text.small", "speedup")].attempts[0][1]


def test_drift_attempts_first_valid_is_final():
    docs = complete_docs()
    key = ("macos-arm64", "cp313")
    first = compare(key, "2026-12-10T01:00:00+00:00", base=111.0, only={"parse.update.realistic"})
    second = compare(key, "2026-12-10T02:00:00+00:00", only={"parse.update.realistic"})
    third = compare(
        key,
        "2026-12-10T03:00:00+00:00",
        ratios={"parse.update.realistic": 1.0},
        only={"parse.update.realistic"},
    )
    rest = compare(key, "2026-12-10T00:00:00+00:00")
    rest["results"] = [r for r in rest["results"] if r["label"] != "parse.update.realistic"]
    docs["compare"][0] = rest
    docs["compare"] += [third, first, second]  # judge sorts by `created`
    docs["compare"].sort(key=lambda d: d["created"])
    items, _ = items_of(docs)
    item = items[("parse.update.realistic", "speedup")]
    assert item.status == "pass" and item.source == second["_file"]
    assert item.attempts[0] == (first["_file"], "invalid: drift +11.0%")
    assert item.attempts[1] == (third["_file"], "ignored: after a valid attempt")
    text = judge.render(SPEC, judge.judge(SPEC, docs), docs, None)
    assert f"| {first['_file']} | invalid: drift +11.0% |" in text and "`uncommitted`" in text
    # three invalid attempts stop the cell
    docs["compare"] = [rest] + [
        compare(key, f"2026-12-10T0{h}:00:00+00:00", base=89.0, only={"parse.update.realistic"})
        for h in (1, 2, 3)
    ]
    items, all_items = items_of(docs)
    item = items[("parse.update.realistic", "speedup")]
    assert item.status == "invalid" and "stop, 3 reached" in item.reason
    assert judge.verdict(all_items) == "INCOMPLETE"


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        (lambda d: d["env"]["base"]["git"].update(commit="0" * 40), "base is not the 3.x tag"),
        (lambda d: d["env"]["head"].update(ref="v4-baseline/3.x-optimised"), "native side"),
        (lambda d: d["env"]["head"]["git"].update(dirty=True), "head tree dirty"),
        (lambda d: d["env"]["head"]["extra"]["core"].update(profile="debug"), "profile debug"),
        (lambda d: d["env"]["head"]["extra"]["core"].update(pyo3_version="0.29.9"), "pyo3"),
        (lambda d: d["env"]["head"]["extra"].update(alloc_stats=False), "alloc-stats"),
        (lambda d: d["settings"].update(gc=True), "protocol"),
        (lambda d: d["settings"].update(repeats=3), "protocol"),
        (lambda d: d["env"]["head"]["python"].update(version="3.14.2"), "interpreters"),
    ],
)
def test_document_problems_make_rows_invalid(edit, problem):
    docs = complete_docs()
    edit(docs["compare"][0])
    items, all_items = items_of(docs)
    assert {i.status for i in items.values() if i.rule != "no-slower median"} == {"invalid"}
    assert problem in items[("parse.update.realistic", "speedup")].attempts[0][1]
    assert judge.verdict(all_items) == "INCOMPLETE"


def test_row_problems():
    docs = complete_docs()
    doc = docs["compare"][0]
    for r in doc["results"]:
        if r["label"] == "parse.update.realistic":
            r["gate"] = {**r["gate"], "threshold": {"ratio": "speedup", "min": 2.0}}
        if r["label"] == "access.first.update.realistic" and r["side"] == "base":
            r["samples"] = r["samples"][:5]
        if r["label"] == "access.warm.update.realistic" and r["side"] == "head":
            r["samples"] = r["samples"][:5]
    docs["frozen"][0]["env"]["cpu"]["model"] = "CPU Y"
    items, _ = items_of(docs)
    why = items[("parse.update.realistic", "speedup")].attempts[0][1]
    assert "gate fields differ" in why and "CPU model" in why
    assert (
        "3.x side sample count"
        in items[("access.first.update.realistic", "slowdown")].attempts[0][1]
    )
    assert (
        "native side sample count"
        in items[("access.warm.update.realistic", "slowdown")].attempts[0][1]
    )
    # linux-x86_64 must run uvloop (gate.toml [platforms.loop]); macOS takes the frozen file's loop
    docs = complete_docs()
    docs["compare"][2]["env"]["base"]["loop"]["name"] = "asyncio"
    items, _ = items_of(docs, ("linux-x86_64", "cp313"))
    assert "gate.toml wants uvloop" in items[("parse.update.realistic", "speedup")].attempts[0][1]


def test_missing_frozen_row_and_3x_status():
    docs = complete_docs()
    docs["frozen"][0]["results"] = [
        r for r in docs["frozen"][0]["results"] if r["label"] != "parse.update.realistic"
    ]
    base = next(
        r
        for r in docs["compare"][0]["results"]
        if r["label"] == "parse.update.text.small" and r["side"] == "base"
    )
    base["status"] = "missing"
    items, _ = items_of(docs)
    assert "no frozen row" in items[("parse.update.realistic", "speedup")].attempts[0][1]
    assert "3.x side missing" in items[("parse.update.text.small", "speedup")].attempts[0][1]


def test_remount_needs_a_checked_document():
    docs = complete_docs()
    key = ("macos-arm64", "cp313")
    alone = compare(key, "2026-12-09T00:00:00+00:00", only={"remount.flat"})
    docs["compare"].insert(0, alone)
    items, _ = items_of(docs)
    item = items[("remount.flat", "native-flat")]
    assert item.attempts[0] == (
        alone["_file"],
        "invalid: no valid drift-checked row in its document",
    )
    assert item.status == "pass" and item.source == docs["compare"][1]["_file"]


def test_remount_row_without_gate_fields_is_invalid_not_a_crash():
    docs = complete_docs()
    head = _set(docs["compare"][0], "remount.flat[input=update.text.small]", "head")
    head.pop("gate")
    items, _ = items_of(docs)
    item = items[("remount.flat", "native-flat")]
    assert "a native row is absent or its gate fields differ" in item.attempts[0][1]


def test_frozen_files_merge_and_reject_duplicates():
    key = ("macos-arm64", "cp313")
    main = frozen(key, only={"parse.update.realistic"})
    main["results"].append(
        row("dispatch.routing.52-handlers[position=first,fsm=on]", 0, status="missing")
    )
    supplement = frozen(
        key, only={"dispatch.routing.52-handlers"}, name="b-gate-baseline-x-dispatch.json"
    )
    index = judge.frozen_index([main, supplement], SPEC)
    assert set(index[key]) == {
        "parse.update.realistic",
        *labels(WORKLOADS["dispatch.routing.52-handlers"]),
    }
    with pytest.raises(ValueError, match="in two frozen files"):
        judge.frozen_index([main, copy.deepcopy(main)], SPEC)
    bad = {**SPEC, "toolchain": {**SPEC["toolchain"], "pyo3": "~=0.30"}}
    with pytest.raises(ValueError, match="only '>=' is read"):
        judge.doc_problems(compare(key), bad)


def test_semantic_items():
    docs = complete_docs()
    docs["semantic"][0]["tests"][0]["outcome"] = "failed"  # macOS or Linux cp311, first id
    items = judge.judge(SPEC, docs)
    failed = [i for i in items if i.status == "fail"]
    assert len(failed) == 1 and failed[0].rule == "semantic"
    docs = complete_docs()
    docs["semantic"] = [d for d in docs["semantic"] if d["env"]["python"]["free_threaded"]]
    docs["semantic"].append(
        semantic(("macos-arm64", ""), free_threaded=True, gil=True, interp="cp314t")
    )
    docs["semantic"][-1]["created"] = "2026-12-09T00:00:00+00:00"
    docs["semantic"].sort(key=lambda d: d["created"])
    items = judge.judge(SPEC, docs)
    semantic_items = [i for i in items if i.rule == "semantic"]
    assert {i.status for i in semantic_items if i.interpreter == "cp311"} == {"incomplete"}
    mac_ft = [
        i for i in semantic_items if i.interpreter == "cp314t" and i.platform == "macos-arm64"
    ]
    assert all(i.status == "pass" for i in mac_ft)
    assert "GIL on" in mac_ft[0].attempts[0][1]
    docs["semantic"][0]["tests"][1]["outcome"] = "skipped"
    docs["semantic"][0]["env"]["git"]["dirty"] = True
    assert judge.semantic_problems(docs["semantic"][0]) == [
        "tree dirty",
        "free-threaded build ran with the GIL on",
    ]


def test_run_semantic_collects_outcomes(monkeypatch, tmp_path):
    import pytest as real_pytest

    tests = [s["test"] for s in SPEC["semantic"]]

    class Report:
        def __init__(self, nodeid, when, outcome):
            self.nodeid, self.when = nodeid, when
            self.failed, self.skipped = outcome == "failed", outcome == "skipped"

    def fake_main(args, plugins):
        assert args[-len(tests) :] == tests
        (collect,) = plugins
        for when in ("setup", "call", "teardown"):
            collect.pytest_runtest_logreport(Report(tests[0], when, "passed"))
        collect.pytest_runtest_logreport(Report(tests[1], "call", "failed"))
        collect.pytest_runtest_logreport(Report(tests[2], "setup", "skipped"))
        return 1

    monkeypatch.setattr(real_pytest, "main", fake_main)
    out = tmp_path / "semantic.json"
    with pytest.raises(SystemExit) as exit_info:  # not every id passed: the CI leg fails
        cli.main(["semantic", "--out", str(out)])
    assert exit_info.value.code == 1
    doc = json.loads(out.read_text())
    assert [t["outcome"] for t in doc["tests"]] == [
        "passed",
        "failed",
        "skipped",
        "not run",
        "not run",
    ]
    assert (
        doc["kind"] == "semantic"
        and doc["pytest_exit"] == 1
        and "gil_enabled" in doc["env"]["python"]
    )


def test_cli_judge_writes_the_block(tmp_path, capsys):
    docs = complete_docs()
    docs["cost"] = [
        {
            "schema": 1,
            "kind": "cost",
            "created": "2026-12-10T00:00:00+00:00",
            "env": env(("macos-arm64", "cp313"), "head"),
            "items": [{"name": "cold release build", "value": 61.2, "unit": "s"}],
            "_file": "b-gate-cost.json",
        }
    ]
    informational = compare(("macos-arm64", "cp313"))
    informational["env"]["base"]["python"]["version"] = "3.11.14"
    informational["env"]["head"]["python"]["version"] = "3.11.14"
    informational["_file"] = "b-gate-info-cp311.json"
    docs["compare"].append(informational)
    # the CLI resolves each measured commit with git: point the documents at a commit it knows
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    for doc in docs["compare"]:
        doc["env"]["head"]["git"]["commit"] = head
    for doc in docs["semantic"]:
        doc["env"]["git"]["commit"] = head
    paths = []
    for kind_docs in docs.values():
        for doc in kind_docs:
            path = tmp_path / doc.pop("_file")
            path.write_text(json.dumps({"schema": 1, **doc}))
            paths.append(path)
    result = tmp_path / "RESULT.md"
    result.write_text(f"# Head\n\n{judge.BEGIN}\nold\n{judge.END}\n\nTail\n")
    cli.main(["judge", *map(str, paths), "--result", str(result)])
    assert capsys.readouterr().out == "verdict: GO\n"
    text = result.read_text()
    assert text.startswith("# Head\n\n<!-- judge:begin -->") and text.endswith(
        "<!-- judge:end -->\n\nTail\n"
    )
    assert "\nold\n" not in text and "**Verdict: GO**" in text
    assert "| b-gate-info-cp311.json | macos-arm64 | cp311 |" in text
    assert "| cold release build | 61.2 | s |" in text
    assert "tracemalloc 0 / tracemalloc 0" not in text
    # no markers: an error, never a rewrite of hand-written text
    result.write_text("# hand-written\n")
    with pytest.raises(ValueError, match="no <!-- judge:begin -->"):
        judge.write_result(result, "x")
    fresh = tmp_path / "new" / "RESULT.md"
    fresh.parent.mkdir()
    judge.write_result(fresh, f"{judge.BEGIN}\nblock\n{judge.END}\n")
    assert fresh.read_text() == f"{judge.BEGIN}\nblock\n{judge.END}\n"
    # text right after the end marker is kept whole
    fresh.write_text(f"{judge.BEGIN}\nold\n{judge.END}## Notes\n")
    judge.write_result(fresh, f"{judge.BEGIN}\nnew\n{judge.END}\n")
    assert fresh.read_text() == f"{judge.BEGIN}\nnew\n{judge.END}\n## Notes\n"


def _set(doc, label, side, **fields):
    row_ = next(r for r in doc["results"] if r["label"] == label and r["side"] == side)
    row_.update(fields)
    return row_


def test_edge_rows():
    key = ("macos-arm64", "cp313")
    docs = complete_docs()
    doc = docs["compare"][0]
    _set(doc, "memory.sustained-gc", "base", sustained={"duration_s": 30})
    _set(doc, "parse.update.text.small", "head", status="n/a", median=0)
    doc["results"] = [
        r
        for r in doc["results"]
        if (r["label"], r["side"]) != ("parse.response.sendMessage", "head")
    ]
    doc["env"]["head"]["extra"]["core"]["pyo3_version"] = "dev"
    items, _ = items_of(docs)
    assert "pyo3 dev" in items[("parse.update.realistic", "speedup")].attempts[0][1]
    why = {
        label: items[(label, rule)].attempts[0][1]
        for label, rule in [
            ("memory.sustained-gc", "growth"),
            ("parse.update.text.small", "speedup"),
            ("parse.response.sendMessage", "speedup"),
        ]
    }
    assert "3.x sustained duration" in why["memory.sustained-gc"]
    assert "native side n/a without a positive median" in why["parse.update.text.small"]
    assert "native side absent" in why["parse.response.sendMessage"]
    # remount: a native row missing fails, a later document is ignored
    docs = complete_docs()
    later = compare(key, "2026-12-11T00:00:00+00:00")
    docs["compare"].insert(1, later)
    _set(docs["compare"][0], "remount.flat[input=update.text.small]", "head", status="missing")
    items, _ = items_of(docs)
    remount = items[("remount.flat", "native-flat")]
    assert (remount.status, remount.reason) == ("fail", "native side missing")
    assert remount.attempts == [(later["_file"], "ignored: after a valid attempt")]
    # remount: an absent or empty native row is invalid
    docs = complete_docs()
    _set(docs["compare"][0], "remount.flat[input=update.text.small]", "head", median=0)
    items, _ = items_of(docs)
    assert (
        "native side ok without a positive median"
        in items[("remount.flat", "native-flat")].attempts[0][1]
    )
    docs["compare"][0]["results"] = [
        r
        for r in docs["compare"][0]["results"]
        if not r["label"].startswith("remount.flat[input=update.text")
    ]
    items, _ = items_of(docs)
    assert "a native row is absent" in items[("remount.flat", "native-flat")].attempts[0][1]


def test_no_slower_median_fails_on_a_missing_cell_and_semantic_edges():
    docs = complete_docs()
    wid = "dispatch.routing.52-handlers"
    _set(docs["compare"][0], f"{wid}[position=mid,fsm=off]", "head", status="missing")
    items, _ = items_of(docs)
    assert items[(wid, "no-slower median")].reason == "a cell has no native result"
    docs = complete_docs()
    first = docs["semantic"][0]
    first["tests"] = first["tests"][1:]  # an id this run did not record: the next run has it
    again = copy.deepcopy(docs["semantic"][0])
    again["tests"] = [{"test": SPEC["semantic"][0]["test"], "outcome": "passed"}]
    again["created"], again["_file"] = "2026-12-11T00:00:00+00:00", "again.json"
    late = copy.deepcopy(again)
    late["created"], late["_file"] = "2026-12-12T00:00:00+00:00", "late.json"
    docs["semantic"] += [again, late]
    items = judge.judge(SPEC, docs)
    sem = [i for i in items if i.rule == "semantic" and i.workload == SPEC["semantic"][0]["id"]]
    plat, interp = key_of_semantic(first)
    (mine,) = [i for i in sem if (i.platform, i.interpreter) == (plat, interp)]
    assert mine.status == "pass" and mine.source == "again.json"
    assert mine.attempts == [("late.json", "ignored: after a valid attempt")]
    first["env"]["extra"] = {"core": None}
    assert judge.semantic_problems(first) == ["no _core"]
    assert judge._fmt(None, "us") == ""


def key_of_semantic(doc):
    return judge.key_of(doc["env"])


def test_cost_helper_edit_toggles_a_real_body_edit(tmp_path):
    from benchmarks.b_gate import cost

    assert cost.EDIT[0] in (ROOT / cost.HELPER).read_text("utf-8")  # the B-10 edit point exists
    helper = tmp_path / cost.HELPER
    helper.parent.mkdir(parents=True)
    helper.write_text(f"fn f() {{ {cost.EDIT[0]} }}\n", "utf-8")
    cost.edit_helper(tmp_path, 0)
    assert cost.EDIT[1] in helper.read_text("utf-8")
    cost.edit_helper(tmp_path, 1)
    assert cost.EDIT[0] in helper.read_text("utf-8")
    with pytest.raises(SystemExit, match="edit point"):
        cost.edit_helper(tmp_path, 1)
    deps = tmp_path / "release" / "deps"
    deps.mkdir(parents=True)
    for name, size in [
        ("_core._core.h-cgu.00.rcgu.o", 3),
        ("_core._core.h-cgu.01.rcgu.o", 7),
        ("_core.pyo3-x.pyo3.y-cgu.0.rcgu.o.rcgu.o", 11),  # a thin-LTO import, not a unit
        ("_core.daubu45ram.rcgu.o", 2),  # the allocator shim
        ("aiogram_core-1.c-cgu.0.rcgu.o", 5),  # not the library target's name
        ("pyo3-x.pyo3.y-cgu.0.rcgu.o", 9),
    ]:
        (deps / name).write_bytes(b"x" * size)
    assert cost.unit_sizes(tmp_path) == [7, 3]
    for unit in deps.glob("_core._core.*"):
        unit.unlink()
    with pytest.raises(SystemExit, match="no _core codegen-unit objects"):
        cost.unit_sizes(tmp_path)  # none found: a failed measurement, never zero bytes


def test_attempt_cap_and_problems_found_before_a_row_is_final():
    key = ("macos-arm64", "cp313")
    only = {"memory.sustained-gc"}
    docs = complete_docs()
    rest = docs["compare"][0]
    rest["results"] = [r for r in rest["results"] if r["label"] != "memory.sustained-gc"]
    # no growth figure: an invalid attempt, so the next run can become final
    first = compare(key, "2026-12-10T01:00:00+00:00", only=only)
    _set(first, "memory.sustained-gc", "head")["sustained"]["growth"] = None
    second = compare(key, "2026-12-10T02:00:00+00:00", only=only)
    docs["compare"] = [rest, first, second]
    items, _ = items_of(docs)
    item = items[("memory.sustained-gc", "growth")]
    assert item.status == "pass" and item.source == second["_file"]
    assert "no native growth figure" in item.attempts[0][1]
    # three invalid attempts stop the cell: a fourth, valid one is never judged
    bad = [compare(key, f"2026-12-10T0{h}:00:00+00:00", base=80.0, only=only) for h in (1, 2, 3)]
    good = compare(key, "2026-12-10T04:00:00+00:00", only=only)
    docs["compare"] = [rest, *bad, good]
    items, _ = items_of(docs)
    item = items[("memory.sustained-gc", "growth")]
    assert item.status == "invalid" and item.reason.endswith("stop, 3 reached")
    assert item.attempts[-1] == (good["_file"], "ignored: 3 invalid attempts reached")


def test_frozen_rows_pair_by_machine_session():
    key = ("linux-x86_64", "cp313")
    docs = complete_docs()
    first_vm = docs["frozen"][2]
    assert key_of_semantic({"env": first_vm["env"]}) == key
    first_vm["env"]["boot"] = "vm-a"
    second_vm = frozen(key, base=200.0, name="b-gate-baseline-linux-x86_64-cp313-b.json")
    second_vm["env"]["boot"] = "vm-b"
    docs["frozen"].append(second_vm)
    on_b = docs["compare"][2]
    for side in ("base", "head"):
        on_b["env"][side]["boot"] = "vm-b"
    for r in on_b["results"]:  # measured on VM b: twice VM a's 3.x numbers
        if r.get("median"):
            r["median"] *= 2
            r["samples"] = [r["median"]] * 7
    items, _ = items_of(docs, key)
    assert items[("parse.update.realistic", "speedup")].status == "pass"
    for side in ("base", "head"):
        on_b["env"][side]["boot"] = "vm-c"  # neither VM's baseline: no pairing
    items, _ = items_of(docs, key)
    why = items[("parse.update.realistic", "speedup")].attempts[0][1]
    assert "no frozen row of this machine session" in why
    docs["frozen"].remove(first_vm)  # one baseline left, of another VM: still not this machine's
    items, _ = items_of(docs, key)
    why = items[("parse.update.realistic", "speedup")].attempts[0][1]
    assert "no frozen row of this machine session" in why
    # one session holding a label twice, or a file without a session beside others, is an error
    twin = copy.deepcopy(second_vm)
    twin["_file"] = "twin.json"
    with pytest.raises(ValueError, match="in two frozen files"):
        judge.frozen_index([second_vm, twin], SPEC)
    plain = copy.deepcopy(second_vm)
    plain["env"].pop("boot")
    for order in ([second_vm, plain], [plain, second_vm]):
        with pytest.raises(ValueError, match="in two frozen files"):
            judge.frozen_index(order, SPEC)


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        (lambda d: d["env"]["git"].update(commit="0" * 40), "not the 3.x tag"),
        (lambda d: d["settings"].update(warmup=2), "not the gate protocol (warmup)"),
        (lambda d: d["env"]["loop"].update(name="asyncio"), "gate.toml wants uvloop"),
    ],
)
def test_frozen_files_must_be_gate_baselines(edit, problem):
    doc = frozen(("linux-x86_64", "cp313"))
    edit(doc)
    with pytest.raises(ValueError, match=re.escape(problem)):
        judge.frozen_index([doc], SPEC)


def test_every_gated_document_measures_the_same_code():
    docs = complete_docs()  # the first gated document (macOS cp313) measured commit f...
    docs["compare"][1]["env"]["head"]["git"]["commit"] = "e" * 40  # macOS cp314: other code
    docs["semantic"][0]["env"]["git"]["commit"] = "e" * 40
    trees = {"f" * 40: "tree-1", "e" * 40: "tree-2"}
    items = judge.judge(SPEC, docs, trees.__getitem__)
    other = [i for i in items if (i.platform, i.interpreter) == ("macos-arm64", "cp314")]
    assert {i.status for i in other if i.rule != "no-slower median"} == {"invalid"}
    assert "measures other code than ffffffffff" in other[0].attempts[0][1]
    sem = [i for i in items if i.rule == "semantic" and i.status != "pass"]
    assert len(sem) == len(SPEC["semantic"])
    assert all("measures other code" in i.attempts[0][1] for i in sem)
    assert judge.verdict(items) == "INCOMPLETE"
    trees["e" * 40] = "tree-1"  # a later commit that changed nothing measured
    assert judge.verdict(judge.judge(SPEC, docs, trees.__getitem__)) == "GO"
    sources = judge.git_sources(ROOT)
    assert sources("HEAD") and sources("0" * 40) == ""


def test_a_commit_git_cannot_resolve_is_not_the_same_code():
    """A shallow checkout resolves no recorded commit: two unknown trees are not equal."""
    docs = complete_docs()
    docs["compare"][1]["env"]["head"]["git"]["commit"] = "e" * 40
    unknown = judge.judge(SPEC, docs, lambda commit: "")
    assert {i.status for i in unknown if i.rule == "semantic"} == {"invalid"}
    assert "source history unavailable for ffffffffff" in unknown[0].attempts[0][1]
    assert judge.verdict(unknown) == "INCOMPLETE"
    trees = {"f" * 40: "tree-1", "e" * 40: ""}
    partial = judge.judge(SPEC, docs, trees.__getitem__)
    other = [i for i in partial if (i.platform, i.interpreter) == ("macos-arm64", "cp314")]
    assert "source history unavailable for eeeeeeeeee" in other[0].attempts[0][1]


def test_semantic_attempt_that_did_not_run_is_invalid():
    docs = complete_docs()
    first = docs["semantic"][0]
    first["tests"][0]["outcome"] = "skipped"
    again = copy.deepcopy(first)
    again["tests"][0]["outcome"] = "passed"
    again["created"], again["_file"] = "2026-12-11T00:00:00+00:00", "again.json"
    docs["semantic"].append(again)
    items = judge.judge(SPEC, docs)
    item = next(
        i for i in items if i.workload == SPEC["semantic"][0]["id"] and i.source == "again.json"
    )
    assert item.status == "pass" and item.attempts[0][1] == "invalid: test skipped"

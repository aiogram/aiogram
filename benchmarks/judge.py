"""B-13: the B gate verdict, read mechanically from ``b_gate/gate.toml``.

``python -m benchmarks judge``.

Inputs are result documents: ``compare`` runs (the tag as base, this checkout as head), the frozen
3.x baselines (``b-gate-baseline-*.json``, merged per platform x interpreter), ``semantic`` runs
(``python -m benchmarks semantic``) and ``cost`` records (informational). The judge writes the
generated block of ``b_gate/RESULT.md`` and prints the verdict.

Rules (gate.toml, ``b_gate/README.md`` rules 8 and 13, the B-13 plan):

- Every gated workload is judged on every gated platform x interpreter. Its cells are the case's
  variants (``dispatch``: 4 positions x FSM on / off).
- A row is valid when its document and its 3.x side pass every check below, decided before any
  ratio is read; an invalid row is re-run, never judged. Its document: the tag's commit as base,
  this checkout (clean, ``aiogram4``, a release ``_core`` with ``alloc-stats`` and the gate.toml
  pyo3) as head, the gate protocol (samples, warm-up, GC off, round-trips), the platform's loop.
  Its 3.x side: status ``ok``, its median within ``[protocol.drift]`` of the frozen row of the same
  label, measured on the frozen file's CPU model and loop. A native-only row (``remount.flat``) is
  valid when every checked row of its document is.
- Attempts: documents are read in ``created`` order and the first valid attempt of a cell is
  final; later ones are listed as ignored. ``MAX_ATTEMPTS`` invalid attempts stop the cell.
- Pass: ``speedup`` base / head >= min, ``slowdown`` head / base <= max, ``no-slower`` every cell's
  95% bootstrap upper bound of head / base <= ``ci_upper_max`` and the median of the cell ratios <=
  ``median_max``, ``native-flat`` native realistic / native text.small <= max, sustained growth <=
  ``growth_max``. A gated row the native side reports ``missing`` fails. Semantic ids pass on every
  gated platform x their interpreters (the free-threaded run with the GIL off).
- Verdict: NO-GO as soon as one valid item fails (the incomplete items are still listed);
  otherwise INCOMPLETE while any item is invalid or unmeasured; otherwise GO.
"""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import benchmarks.cases.gate  # noqa: F401  registers the gate cases (labels per variant)
from benchmarks.harness import (
    REGISTRY,
    Corpus,
    Settings,
    interpreter_tag,
    load_document,
    load_gate,
    platform_key,
    process_env,
    tree_env,
    variant_label,
)

BEGIN, END = "<!-- judge:begin -->", "<!-- judge:end -->"
MAX_ATTEMPTS = 3
PROTOCOL = ("repeats", "warmup", "min_sample_s", "round_trips")  # Settings defaults = gate run
NATIVE_ONLY = {"native-flat"}


@dataclass
class Item:
    """One judged line: a row, a workload aggregate or a semantic id, per platform x interp."""

    platform: str
    interpreter: str
    workload: str
    label: str
    rule: str
    status: str  # pass | fail | invalid | incomplete
    value: float | None = None
    reason: str = ""
    source: str = ""
    base: dict[str, Any] | None = None
    head: dict[str, Any] | None = None
    attempts: list[tuple[str, str]] = field(default_factory=list)  # (file, invalid / ignored why)


def key_of(env: dict[str, Any]) -> tuple[str, str]:
    return platform_key(env), interpreter_tag(env)


def _version(text: str | None) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in (text or "").split(".")[:2])
    except ValueError:
        return ()


# -- inputs ------------------------------------------------------------------------------------


def classify(paths: list[Path]) -> dict[str, list[dict[str, Any]]]:
    """Documents by role; each carries its file name as ``_file``."""
    out: dict[str, list[dict[str, Any]]] = {
        "frozen": [],
        "compare": [],
        "semantic": [],
        "cost": [],
    }
    for path in paths:
        doc = load_document(path)
        doc["_file"] = path.name
        if doc["kind"] == "run" and path.name.startswith("b-gate-baseline-"):
            out["frozen"].append(doc)
        elif doc["kind"] in out:
            out[doc["kind"]].append(doc)
    for docs in out.values():
        docs.sort(key=lambda d: (d["created"], d["_file"]))
    return out


def frozen_index(
    frozen: list[dict[str, Any]],
) -> dict[tuple[str, str], dict[str, tuple[dict[str, Any], dict[str, Any]]]]:
    """Usable frozen rows (``ok``, median > 0) per platform x interpreter and label."""
    index: dict[tuple[str, str], dict[str, tuple[dict[str, Any], dict[str, Any]]]] = {}
    for doc in frozen:
        rows = index.setdefault(key_of(doc["env"]), {})
        for row in doc["results"]:
            if row.get("status") != "ok" or not row.get("median", 0) > 0:
                continue
            if row["label"] in rows:
                msg = f"{row['label']}: in two frozen files ({rows[row['label']][1]['_file']}, "
                raise ValueError(msg + f"{doc['_file']})")
            rows[row["label"]] = (row, doc)
    return index


def doc_problems(doc: dict[str, Any], spec: dict[str, Any]) -> list[str]:
    """What makes every gated row of a compare document invalid."""
    base, head = doc["env"]["base"], doc["env"]["head"]
    problems = []
    if base["git"]["commit"] != spec["baseline"]["commit"] or base.get("adapter") != "aiogram3":
        problems.append("base is not the 3.x tag")
    core = (head.get("extra") or {}).get("core") or {}
    if head.get("ref") != "WORKTREE" or head.get("adapter") != "aiogram4" or not core:
        problems.append("head is not this checkout's native side")
    if head["git"].get("dirty"):
        problems.append("head tree dirty")
    if core and core.get("profile") != spec["toolchain"]["build"]:
        problems.append(f"_core profile {core.get('profile')}")
    wanted = spec["toolchain"]["pyo3"]
    if not wanted.startswith(">="):
        msg = f"gate.toml [toolchain] pyo3 = {wanted!r}: only '>=' is read"
        raise ValueError(msg)
    if core and _version(core.get("pyo3_version")) < _version(wanted[2:]):
        problems.append(f"pyo3 {core.get('pyo3_version')}")
    if core and not (head.get("extra") or {}).get("alloc_stats"):
        problems.append("_core without alloc-stats")
    if key_of(base) != key_of(head):
        problems.append("base and head on different interpreters")
    settings, defaults = doc["settings"], Settings()
    protocol = [name for name in PROTOCOL if settings.get(name) != getattr(defaults, name)]
    if protocol or settings.get("gc") or settings.get("repeats") != spec["protocol"]["samples"]:
        problems.append(f"not the gate protocol ({', '.join(protocol) or 'gc / samples'})")
    loop = spec["platforms"]["loop"].get(platform_key(base), "auto")
    if loop != "auto" and base["loop"]["name"] != loop:
        problems.append(f"loop {base['loop']['name']}, gate.toml wants {loop}")
    return problems


def row_problems(
    base: dict[str, Any] | None,
    head: dict[str, Any] | None,
    frozen: tuple[dict[str, Any], dict[str, Any]] | None,
    doc: dict[str, Any],
    workload: dict[str, Any],
    max_deviation: float,
) -> list[str]:
    """What makes one gated row invalid (3.x side and protocol only; never the ratio)."""
    problems = []
    for row in (base, head):
        gate = (row or {}).get("gate") or {}
        if row and (
            gate.get("threshold") != workload["threshold"]
            or gate.get("inputs") != workload["inputs"]
        ):
            problems.append(f"{row.get('side')}: gate fields differ from gate.toml")
    if base is None or base.get("status") != "ok" or not base.get("median", 0) > 0:
        return [*problems, f"3.x side {base.get('status') if base else 'absent'}"]
    if len(base["samples"]) != doc["settings"]["repeats"]:
        problems.append("3.x side sample count")
    if (
        "duration_s" in workload
        and (base.get("sustained") or {}).get("duration_s") != workload["duration_s"]
    ):
        problems.append("3.x sustained duration")
    if frozen is None:
        return [*problems, "no frozen row"]
    want, frozen_doc = frozen
    deviation = base["median"] / want["median"] - 1
    if abs(deviation) > max_deviation:
        problems.append(f"drift {deviation:+.1%}")
    if frozen_doc["env"]["cpu"]["model"] != doc["env"]["base"]["cpu"]["model"]:
        problems.append("CPU model differs from the frozen baseline")
    if frozen_doc["env"]["loop"]["name"] != doc["env"]["base"]["loop"]["name"]:
        problems.append("loop differs from the frozen baseline")
    return problems


# -- judging -----------------------------------------------------------------------------------


def _rows(doc: dict[str, Any], label: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    sides = {r.get("side"): r for r in doc["results"] if r["label"] == label}
    return sides.get("base"), sides.get("head")


def _head_problem(head: dict[str, Any] | None, doc: dict[str, Any]) -> str | None:
    """A native side that ran but has no usable number (``missing`` is a fail, not this)."""
    if head is None:
        return "native side absent"
    if head["status"] == "missing":
        return None
    if head["status"] != "ok" or not head.get("median", 0) > 0:
        return f"native side {head['status']} without a positive median"
    if len(head["samples"]) != doc["settings"]["repeats"]:
        return "native side sample count"
    return None


class Cell:
    """The attempts of one label on one platform x interpreter; the first valid one is final."""

    def __init__(self) -> None:
        self.attempts: list[tuple[str, str]] = []
        self.final: tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None] | None = (
            None
        )


def select(
    docs: list[dict[str, Any]],
    labels: list[str],
    problems_of: Any,
) -> dict[str, Cell]:
    cells = {label: Cell() for label in labels}
    for doc in docs:
        for label, cell in cells.items():
            base, head = _rows(doc, label)
            if base is None and head is None:
                continue
            if cell.final is not None:
                cell.attempts.append((doc["_file"], "ignored: after a valid attempt"))
                continue
            problems = problems_of(doc, label, base, head)
            if problems:
                cell.attempts.append((doc["_file"], "invalid: " + "; ".join(problems)))
            else:
                cell.final = (doc, base, head)
    return cells


def judge(spec: dict[str, Any], docs: dict[str, list[dict[str, Any]]]) -> list[Item]:
    """Every gated item on every gated platform x interpreter, and the semantic ids."""
    frozen = frozen_index(docs["frozen"])
    max_dev = spec["protocol"]["drift"]["max_deviation"]
    items: list[Item] = []
    for platform in spec["platforms"]["gated"]:
        for interp in spec["interpreters"]["gated"]:
            key = (platform, interp)
            mine = [d for d in docs["compare"] if key_of(d["env"]["base"]) == key]
            checked = _checked_documents(spec, mine, frozen.get(key, {}), max_dev)
            for workload in spec["workload"]:
                if "threshold" in workload:
                    items += _workload_items(
                        spec, key, workload, mine, frozen.get(key, {}), checked, max_dev
                    )
    return items + _semantic_items(spec, docs["semantic"])


def _checked_documents(
    spec: dict[str, Any],
    docs: list[dict[str, Any]],
    frozen: dict[str, Any],
    max_dev: float,
) -> set[str]:
    """Documents with at least one drift-checked gated row, all valid (``remount.flat``)."""
    ok = set()
    for doc in docs:
        rows = [
            (workload, label, *_rows(doc, label))
            for workload in spec["workload"]
            if "threshold" in workload and workload["threshold"].get("ratio") not in NATIVE_ONLY
            for label in _labels(workload["id"])
        ]
        rows = [row for row in rows if row[2] is not None]
        if (
            rows
            and not doc_problems(doc, spec)
            and not any(
                row_problems(base, head, frozen.get(label), doc, workload, max_dev)
                for workload, label, base, head in rows
            )
        ):
            ok.add(doc["_file"])
    return ok


def _labels(workload_id: str) -> list[str]:
    return [variant_label(workload_id, v) for v in REGISTRY[workload_id].expand()]


def _workload_items(  # noqa: PLR0913
    spec: dict[str, Any],
    key: tuple[str, str],
    workload: dict[str, Any],
    docs: list[dict[str, Any]],
    frozen: dict[str, Any],
    checked: set[str],
    max_dev: float,
) -> list[Item]:
    threshold, wid = workload["threshold"], workload["id"]
    rule = threshold.get("ratio", "growth")
    labels = _labels(wid)
    if rule in NATIVE_ONLY:
        return [_native_flat(key, workload, docs, labels, checked, spec)]

    def problems_of(doc: dict[str, Any], label: str, base: Any, head: Any) -> list[str]:
        problems = doc_problems(doc, spec) + row_problems(
            base, head, frozen.get(label), doc, workload, max_dev
        )
        head_problem = _head_problem(head, doc)
        return problems + ([head_problem] if head_problem else [])

    cells = select(docs, labels, problems_of)
    items = [_row_item(key, workload, label, cells[label], docs) for label in labels]
    if rule == "no-slower":
        items.append(_no_slower_median(key, workload, items))
    return items


def _item(key: tuple[str, str], workload: dict[str, Any], label: str, rule: str) -> Item:
    return Item(key[0], key[1], workload["id"], label, rule, "incomplete")


def _row_item(  # noqa: C901, PLR0912
    key: tuple[str, str],
    workload: dict[str, Any],
    label: str,
    cell: Cell,
    docs: list[dict[str, Any]],
) -> Item:
    threshold = workload["threshold"]
    rule = threshold.get("ratio", "growth")
    item = _item(key, workload, label, "no-slower cell" if rule == "no-slower" else rule)
    item.attempts = cell.attempts
    invalid = sum(1 for _, why in cell.attempts if why.startswith("invalid"))
    if cell.final is None:
        item.status = "invalid" if invalid else "incomplete"
        item.reason = "not measured" if not invalid else f"{invalid} invalid attempt(s)"
        if invalid >= MAX_ATTEMPTS:
            item.reason += f": stop, {MAX_ATTEMPTS} reached"
        return item
    doc, base, head = cell.final
    item.source, item.base, item.head = doc["_file"], base, head
    assert head is not None and base is not None
    if head["status"] == "missing":
        item.status, item.reason = "fail", f"native side missing ({head.get('reason', '')})"
        return item
    if rule == "growth":
        growth = (head.get("sustained") or {}).get("growth")
        if growth is None or head["sustained"].get("duration_s") != workload["duration_s"]:
            item.status, item.reason = "invalid", "no growth figure for the gated window"
            return item
        item.value = growth
        item.status = "pass" if growth <= threshold["growth_max"] else "fail"
        return item
    ratio = head["median"] / base["median"]
    if rule == "speedup":
        item.value = 1 / ratio
        item.status = "pass" if item.value >= threshold["min"] else "fail"
    elif rule == "slowdown":
        item.value = ratio
        item.status = "pass" if ratio <= threshold["max"] else "fail"
    else:  # no-slower cell: the bootstrap CI of this document's comparison row
        stats = next((c for c in doc.get("comparison", []) if c["label"] == label), None)
        if stats is None or not stats.get("ci95"):
            item.status, item.reason = "invalid", "no bootstrap CI"
            return item
        item.value = 1 + stats["ci95"][1]
        item.reason = f"ratio {ratio:.4f}"
        item.status = "pass" if item.value <= threshold["ci_upper_max"] else "fail"
    return item


def _no_slower_median(key: tuple[str, str], workload: dict[str, Any], cells: list[Item]) -> Item:
    item = _item(key, workload, workload["id"], "no-slower median")
    if any(c.status in {"invalid", "incomplete"} for c in cells):
        item.reason = "waits for every cell"
        return item
    if any(c.head is None or c.head["status"] != "ok" for c in cells):
        item.status, item.reason = "fail", "a cell has no native result"
        return item
    ratios = [c.head["median"] / c.base["median"] for c in cells if c.head and c.base]
    item.value = statistics.median(ratios)
    item.reason = f"median of {len(ratios)} cell ratio(s)"
    item.status = "pass" if item.value <= workload["threshold"]["median_max"] else "fail"
    return item


def _native_flat(
    key: tuple[str, str],
    workload: dict[str, Any],
    docs: list[dict[str, Any]],
    labels: list[str],
    checked: set[str],
    spec: dict[str, Any],
) -> Item:
    """Both native rows from one document whose checked rows are all valid."""
    item = _item(key, workload, workload["id"], "native-flat")
    item.reason = "not measured"
    for doc in docs:
        heads = [_rows(doc, label)[1] for label in labels]  # gate.toml order: realistic, small
        if all(h is None for h in heads):
            continue
        if item.source:
            item.attempts.append((doc["_file"], "ignored: after a valid attempt"))
            continue
        problems = doc_problems(doc, spec)
        if not problems and doc["_file"] not in checked:
            problems.append("no valid drift-checked row in its document")
        if any(h is None or h["gate"]["threshold"] != workload["threshold"] for h in heads):
            problems.append("a native row is absent or its gate fields differ")
        elif not all(h["status"] == "missing" or h.get("median", 0) > 0 for h in heads if h):
            problems.append("no native median")
        if problems:
            item.attempts.append((doc["_file"], "invalid: " + "; ".join(problems)))
            continue
        item.source, item.reason = doc["_file"], ""
        realistic, small = heads
        assert realistic is not None and small is not None
        if "missing" in {realistic["status"], small["status"]}:
            item.status, item.reason = "fail", "native side missing"
            continue
        item.head, item.base = realistic, small  # rendered as realistic / text.small
        item.value = realistic["median"] / small["median"]
        item.status = "pass" if item.value <= workload["threshold"]["max"] else "fail"
    invalid = sum(1 for _, why in item.attempts if why.startswith("invalid"))
    if item.status == "incomplete" and invalid:
        item.status, item.reason = "invalid", f"{invalid} invalid attempt(s)"
    return item


def _semantic_items(spec: dict[str, Any], docs: list[dict[str, Any]]) -> list[Item]:
    items = []
    for entry in spec.get("semantic", []):
        for platform in spec["platforms"]["gated"]:
            for interp in entry["interpreters"]:
                item = Item(platform, interp, entry["id"], entry["test"], "semantic", "incomplete")
                for doc in docs:
                    if key_of(doc["env"]) != (platform, interp):
                        continue
                    outcome = next(
                        (t["outcome"] for t in doc["tests"] if t["test"] == entry["test"]), None
                    )
                    if outcome is None:
                        continue
                    if item.source:
                        item.attempts.append((doc["_file"], "ignored: after a valid attempt"))
                        continue
                    problems = semantic_problems(doc)
                    if problems:
                        item.attempts.append((doc["_file"], "invalid: " + "; ".join(problems)))
                        continue
                    item.source = doc["_file"]
                    item.reason = outcome
                    item.status = {"passed": "pass", "failed": "fail"}.get(outcome, "invalid")
                items.append(item)
    return items


def semantic_problems(doc: dict[str, Any]) -> list[str]:
    env = doc["env"]
    problems = []
    if env["git"].get("dirty"):
        problems.append("tree dirty")
    if not (env.get("extra") or {}).get("core"):
        problems.append("no _core")
    if env["python"]["free_threaded"] and env["python"]["gil_enabled"]:
        problems.append("free-threaded build ran with the GIL on")
    return problems


def verdict(items: list[Item]) -> str:
    if any(i.status == "fail" for i in items):
        return "NO-GO"
    if any(i.status in {"invalid", "incomplete"} for i in items):
        return "INCOMPLETE"
    return "GO"


# -- semantic runs -----------------------------------------------------------------------------


def run_semantic(repo: Path) -> dict[str, Any]:
    """Run gate.toml's semantic test ids in this interpreter; their outcomes and the env."""
    import pytest  # noqa: PLC0415  dev tooling; the test group is installed where this runs

    tests = [entry["test"] for entry in load_gate().get("semantic", [])]
    outcomes: dict[str, str] = {}

    class Collect:
        @staticmethod
        def pytest_runtest_logreport(report: Any) -> None:
            if report.failed:
                outcomes[report.nodeid] = "failed"
            elif report.skipped and outcomes.get(report.nodeid) != "failed":
                outcomes[report.nodeid] = "skipped"
            elif report.when == "call" and report.nodeid not in outcomes:
                outcomes[report.nodeid] = "passed"

    cwd = Path.cwd()
    os.chdir(repo)
    try:
        exit_code = pytest.main(["-p", "no:cacheprovider", "-q", *tests], plugins=[Collect()])
    finally:
        os.chdir(cwd)
    env = process_env("asyncio", Corpus())  # after the tests: an import may turn the GIL back on
    env.update(tree_env(repo))
    return {
        "schema": 1,
        "kind": "semantic",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "argv": sys.argv,
        "env": env,
        "pytest_exit": int(exit_code),
        "tests": [{"test": t, "outcome": outcomes.get(t, "not run")} for t in tests],
    }


# -- RESULT.md ---------------------------------------------------------------------------------


def _fmt(value: float | None, unit: str) -> str:
    if value is None:
        return ""
    return f"{value:,.0f}" if unit == "B" else f"{value:,.3f}"


def _spread(row: dict[str, Any] | None) -> str:
    if not row or "median" not in row:
        return (row or {}).get("status", "")
    unit = row["unit"]
    return f"{_fmt(row['median'], unit)} ({_fmt(row['p5'], unit)}..{_fmt(row['p95'], unit)})"


def _memory(row: dict[str, Any] | None) -> str:
    """gate.toml [memory].alongside: tracemalloc and the counting allocator next to RSS."""
    memory = (row or {}).get("memory") or {}
    traced = (memory.get("tracemalloc") or {}).get("retained")
    alloc = (memory.get("rss") or {}).get("alloc_stats_per_object")
    parts = [f"tracemalloc {traced:,}" if traced is not None else ""]
    parts.append(f"alloc_stats {alloc:,.0f}" if alloc is not None else "")
    return ", ".join(p for p in parts if p)


def _threshold(workload: dict[str, Any] | None, rule: str) -> str:
    t = (workload or {}).get("threshold") or {}
    return {
        "speedup": f">= {t.get('min')}",
        "slowdown": f"<= {t.get('max')}",
        "no-slower cell": f"CI upper <= {t.get('ci_upper_max')}",
        "no-slower median": f"<= {t.get('median_max')}",
        "native-flat": f"<= {t.get('max')}",
        "growth": f"<= {t.get('growth_max')}",
        "semantic": "passed",
    }.get(rule, "")


def render(
    spec: dict[str, Any],
    items: list[Item],
    docs: dict[str, list[dict[str, Any]]],
    judge_commit: str | None,
) -> str:
    workloads = {w["id"]: w for w in spec["workload"]}
    lines = [
        BEGIN,
        "<!-- generated by `python -m benchmarks judge`; edit outside the markers -->",
        "",
        f"**Verdict: {verdict(items)}** ({sum(i.status == 'pass' for i in items)} pass, "
        f"{sum(i.status == 'fail' for i in items)} fail, "
        f"{sum(i.status in {'invalid', 'incomplete'} for i in items)} invalid or incomplete, "
        f"of {len(items)} gated items). Judge: `{judge_commit or 'uncommitted'}`.",
        "",
        "### Gated items",
        "",
        "| platform | interp. | item | rule | value | 3.x median (p5..p95) "
        "| native median (p5..p95) "
        "| unit | memory (3.x / native) | status | source |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i in items:
        unit = (i.head or i.base or {}).get("unit", "")
        value = "" if i.value is None else f"{i.value:.4f}"
        memory = ""
        if workloads.get(i.workload, {}).get("metric") == "memory":
            memory = f"{_memory(i.base)} / {_memory(i.head)}"
        status = f"**{i.status}**" + (f": {i.reason}" if i.reason else "")
        lines.append(
            f"| {i.platform} | {i.interpreter} | `{i.label}` | {i.rule} "
            f"{_threshold(workloads.get(i.workload), i.rule)} | {value} | {_spread(i.base)} | "
            f"{_spread(i.head)} | {unit} | {memory} | {status} | {i.source} |"
        )
    attempts = [(i, f, why) for i in items for f, why in i.attempts]
    if attempts:
        lines += ["", "### Attempts not used", "", "| item | platform | interp. | file | why |"]
        lines.append("|---|---|---|---|---|")
        lines += [
            f"| `{i.label}` | {i.platform} | {i.interpreter} | {f} | {why} |"
            for i, f, why in attempts
        ]
    lines += [
        "",
        "### Run records",
        "",
        "| file | kind | platform | interp. | created | CPU | load (start / end) |",
    ]
    lines.append("|---|---|---|---|---|---|---|")
    for kind in ("frozen", "compare", "semantic", "cost"):
        for doc in docs[kind]:
            env = doc["env"]["base"] if doc["kind"] == "compare" else doc["env"]
            load = doc.get("host_load") or {}
            lines.append(
                f"| {doc['_file']} | {kind} | {platform_key(env)} | {interpreter_tag(env)} | "
                f"{doc['created']} | {env['cpu']['model']} | "
                f"{load.get('start', '')} / {load.get('end', '')} |"
            )
    lines += _informational(spec, docs)
    lines.append(END)
    return "\n".join(lines) + "\n"


def _informational(spec: dict[str, Any], docs: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Every compare row the gate does not judge (informational workloads and interpreters)."""
    compares, costs = docs["compare"], docs["cost"]
    gated_keys = {
        (p, i) for p in spec["platforms"]["gated"] for i in spec["interpreters"]["gated"]
    }
    gated_ids = {w["id"] for w in spec["workload"] if "threshold" in w}
    lines = ["", "### Informational", ""]
    if compares:
        lines += [
            "| file | platform | interp. | case | unit | 3.x median | native median | head / base "
            "| 95% CI of head / base |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    for doc in compares:
        key = key_of(doc["env"]["base"])
        for c in doc.get("comparison", []):
            if key in gated_keys and c["case"] in gated_ids:  # judged above
                continue
            base, head = (row or {} for row in _rows(doc, c["label"]))
            unit = head.get("unit", "")
            ratio = "" if c["delta_median"] is None else f"{1 + c['delta_median']:.4f}"
            ci = f"{1 + c['ci95'][0]:.4f}..{1 + c['ci95'][1]:.4f}" if c.get("ci95") else ""
            lines.append(
                f"| {doc['_file']} | {key[0]} | {key[1]} | `{c['label']}` | {unit} "
                f"| {_fmt(base.get('median'), unit)} | {_fmt(head.get('median'), unit)} "
                f"| {ratio} | {ci} |"
            )
    for doc in costs:
        lines += ["", f"Cost, `{doc['_file']}`:", "", "| item | value | unit |", "|---|---|---|"]
        lines += [f"| {c['name']} | {c['value']} | {c['unit']} |" for c in doc["items"]]
    return lines


def write_result(path: Path, block: str) -> None:
    """Replace the generated block of RESULT.md (or create the file with only that block)."""
    text = path.read_text("utf-8") if path.exists() else BEGIN + "\n" + END + "\n"
    start, end = text.find(BEGIN), text.find(END)
    if start < 0 or end < start:
        msg = f"{path}: no {BEGIN} ... {END} block"
        raise ValueError(msg)
    path.write_text(text[:start] + block + text[end + len(END) + 1 :], encoding="utf-8")


def main(paths: list[Path], result: Path | None, repo: Path) -> str:
    spec = load_gate()
    docs = classify(paths)
    items = judge(spec, docs)
    commit = subprocess.run(
        ["git", "log", "-1", "--format=%h", "--", "benchmarks/judge.py"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    block = render(spec, items, docs, commit or None)
    if result is not None:
        write_result(result, block)
    return verdict(items)

"""B-13 informational cost (codex §10, 13 §7): build times, ``.so`` size, ``_core`` import cost.

Never gated: gate.toml judges no absolute number, and I-06 owns the build-cost guard (B25).
Runs on a scratch copy of HEAD (``git archive``) with its own cargo target directory, so the
first build of each profile is cold (dependencies included). The helper edit is the B-10 one: a
real body edit in ``user_ext.rs``, not a ``touch`` (which times only a relink)::

    python -m benchmarks.b_gate.cost --out benchmarks/results/b-gate-<date>-<platform>-cost.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmarks.harness import PACKAGE, Corpus, process_env, tree_env

REPO = PACKAGE.parent
MATURIN = ["uvx", "--from", "maturin>=1.14,<2", "maturin"]
HELPER = Path("crates/aiogram-core/src/views/types/user_ext.rs")
EDIT = ('format!("{} {last}", user.first_name)', 'format!("{} {last} ", user.first_name)')
REPEATS = 3
IMPORTS = 7
# a fresh interpreter: load only the extension (no `aiogram` package), time it, read its footprint
IMPORT_PROBE = """
import importlib.util, json, sys, time
sys.path.insert(0, sys.argv[2])
from benchmarks import memory
before = memory.rss_value(memory.rss())
started = time.perf_counter()
spec = importlib.util.spec_from_file_location("aiogram._core", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
elapsed = time.perf_counter() - started
print(json.dumps({"s": elapsed, "rss": memory.rss_value(memory.rss()) - before}))
"""


def build(tree: Path, profile: str, target: Path, out: Path, rustflags: str = "") -> float:
    """``maturin build`` of the scratch tree; seconds."""
    env = {**os.environ, "CARGO_TARGET_DIR": str(target)}
    if rustflags:
        env["RUSTFLAGS"] = rustflags
    cmd = [*MATURIN, "build", "--profile", profile, "-i", sys.executable, "-o", str(out)]
    started = time.perf_counter()
    subprocess.run(cmd, cwd=tree, env=env, check=True, capture_output=True)
    return time.perf_counter() - started


def edit_helper(tree: Path, n: int) -> None:
    path = tree / HELPER
    text = path.read_text("utf-8")
    old, new = EDIT if n % 2 == 0 else EDIT[::-1]
    if old not in text:
        msg = f"{HELPER}: the B-10 edit point {old!r} is gone"
        raise SystemExit(msg)
    path.write_text(text.replace(old, new), "utf-8")


def extension(wheels: Path, dest: Path) -> Path:
    """The ``aiogram/_core`` extension out of the newest wheel."""
    wheel = max(wheels.glob("*.whl"), key=lambda p: p.stat().st_mtime)
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.startswith("aiogram/_core."))
        return Path(archive.extract(name, dest))


def import_cost(so: Path) -> tuple[float, float]:
    """Median seconds and footprint bytes of loading ``_core`` in ``IMPORTS`` fresh processes."""
    runs = []
    for _ in range(IMPORTS):
        out = subprocess.run(
            [sys.executable, "-I", "-c", IMPORT_PROBE, str(so), str(REPO)],
            check=True,
            capture_output=True,
            text=True,
        )
        runs.append(json.loads(out.stdout))
    return statistics.median(r["s"] for r in runs), statistics.median(r["rss"] for r in runs)


def unit_sizes(target: Path) -> list[int]:
    """Object size per codegen unit of aiogram-core (``-C save-temps``), largest first.

    The library target is ``_core`` (``crates/aiogram-core/Cargo.toml``), a cdylib with no hash
    in its file name, so its units are ``_core._core.<hash>-cgu.<n>.rcgu.o``; the other
    ``_core.*`` objects are thin-LTO imports of dependencies and the allocator shim. None found
    is a failed measurement, not zero bytes.
    """
    objects = target.glob("release/deps/_core._core.*-cgu.*.rcgu.o")
    sizes = sorted((p.stat().st_size for p in objects), reverse=True)
    if not sizes:
        msg = f"no _core codegen-unit objects under {target}/release/deps (-C save-temps)"
        raise SystemExit(msg)
    return sizes


def measure(tree: Path, work: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def item(name: str, value: float, unit: str) -> None:
        items.append({"name": name, "value": round(value, 3), "unit": unit})

    edits = 0
    for profile in ("dev", "release"):
        target, wheels = work / f"target-{profile}", work / f"wheels-{profile}"
        item(f"cold build, {profile}", build(tree, profile, target, wheels), "s")
        times = []
        for _ in range(REPEATS):
            edit_helper(tree, edits)
            edits += 1
            times.append(build(tree, profile, target, wheels))
        item(
            f"helper-edit rebuild, {profile} (median of {REPEATS})", statistics.median(times), "s"
        )
        so = extension(wheels, work / f"so-{profile}")
        item(f".so size, {profile}", so.stat().st_size, "B")
        if profile == "release":
            seconds, rss = import_cost(so)
            item(f"_core import, release (median of {IMPORTS} processes)", seconds * 1e3, "ms")
            item(f"_core import footprint, release (median of {IMPORTS})", rss, "B")
    target = work / "target-save-temps"
    build(tree, "release", target, work / "wheels-save-temps", "-C save-temps")
    sizes = unit_sizes(target)
    item("codegen units, release (-C save-temps)", len(sizes), "")
    item("unit object size, total", sum(sizes), "B")
    item("unit object size, largest", sizes[0], "B")
    item("unit object size, median", statistics.median(sizes), "B")
    return items


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m benchmarks.b_gate.cost", description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="aiogram-cost-") as tmp:
        work = Path(tmp)
        tree = work / "tree"
        tree.mkdir()
        archive = subprocess.Popen(["git", "archive", head], cwd=REPO, stdout=subprocess.PIPE)
        with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
            tar.extractall(tree, filter="data")
        if archive.wait():
            raise SystemExit("git archive failed")
        items = measure(tree, work)
    env = process_env("n/a", Corpus())
    env.update(tree_env(REPO))
    doc = {
        "schema": 1,
        "kind": "cost",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "argv": sys.argv,
        "env": env,
        "items": items,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    sys.stdout.writelines(f"{i['name']:55} {i['value']:>14} {i['unit']}\n" for i in items)


if __name__ == "__main__":
    main()

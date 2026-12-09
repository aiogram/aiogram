# Benchmarks

Dev tooling, not shipped in the sdist or wheel. The inputs are the pinned corpus in
[`corpus/`](corpus/README.md) (A-04). The harness here (A-05) is the one way every 3.x and 4.x
performance change is measured.

```
uv run python -m benchmarks run     --cases <id,...|all|gate> [--ref <git-ref>] [--out <file>|auto]
uv run python -m benchmarks compare --base <git-ref> --head <git-ref|WORKTREE> --cases <id,...> [--out …]
uv run python -m benchmarks report  <a.json> [<b.json>] [--baseline <frozen.json> ...]
uv run python -m benchmarks selfcheck       # the memory estimators on 100 MB (B-02)
uv run python -m benchmarks semantic --out <file>   # the gate's [[semantic]] test ids (B-13)
uv run python -m benchmarks judge [<file> ...] [--result <md>]   # the B gate verdict (B-13)
uv run python -m benchmarks.b_gate.cost --out <file>  # build / import cost, informational (B-13)
make bench                                  # run --cases all; extra flags: make bench args="--out …"
```

`make bench` builds the extension with the `alloc-stats` feature (`make bench features=` without it).
A plain `uv run` afterwards rebuilds the extension without the feature: after `make bench`, run the
harness with `uv run --no-sync python -m benchmarks …`.

- **Case ids.** Case ids are the A-04 corpus ids (`update.realistic`, `routing.52-handlers`, …).
  - `all` means every case the harness has.
  - Routing cases run once per variant, e.g. `routing.52-handlers[fsm=on]` and `[fsm=off]`.
  - An id that is in `MANIFEST.toml` but has no case is reported as `missing`.
- **`gate`.** `--cases gate` is every workload of the B gate spec
  ([`b_gate/gate.toml`](b_gate/gate.toml)), in its order; `all` includes them too (see *B gate*).
- **`--loop`.** Picks the event loop: `auto` (the default) uses uvloop when it is importable.
- **`--adapter`.** `auto` (the default) picks `aiogram4` when the side has `aiogram._core`, else
  the adapter of its `aiogram.__version__` major.
- **`--ref`.** `run --ref <git-ref>` measures that ref's installed aiogram with this checkout's
  harness, as one side of `compare` would (the frozen baseline is recorded this way).
- **Sustained mode.** `--gc-on --duration 30s --interval 1s` switches every selected case to GC-on
  mode: it records throughput per interval and the RSS drift. `memory.update.sustained-gc` always
  runs this way.

## Method

These rules come from 01 §5.6 and codex-review §10. They apply to every case, inside a warm
process:

1. **Warm-up.** Before every sample set, 20 HTTP round-trips go through the side's aiohttp
   `Bot` session to a fake Bot API in the worker, alternating `sendMessage` and `getUpdates`
   (gate.toml `[protocol.warmup]`, 01 §5.6). Each result records them under `warmup`, and a
   sample without them fails. Then 20 calls of the case itself.
2. **GC off.** GC is off while sampling, apart from the sustained mode.
3. **Calibration.** The loop count is calibrated so that one sample takes at least 0.2 s.
4. **Samples.** There are **7 samples**. The result file stores the median, the IQR, p5/p95,
   min/max and every raw sample, in µs per call.

**Memory** (R04):

- **tracemalloc:** `tracemalloc` peak and retained bytes of one call, for the decode cases.
- **`memory.update.retained-100k`:** RSS per retained `update.realistic`. A fresh process holds
  100 000 of them, an empty process does the same imports and one decode, and the difference is
  divided by N.
- **`memory.response.retained-child`:** the same method for one `message.chat` kept from each
  decoded `getUpdates` batch of 100.
- **RSS readings:** current RSS comes from `/proc/self/statm` on Linux and from `phys_footprint`
  (`proc_pid_rusage`) on macOS; elsewhere it is peak RSS, `ru_maxrss`, normalised to bytes. Each
  result names its `source`. Retained bytes must be written: untouched zero pages are not resident.
- **Native allocations:** an `alloc-stats` build counts every Rust allocation
  (`aiogram._core._alloc_stats() -> (live, peak)`, private, bench builds only). Each RSS reading
  carries it, and an RSS result adds `alloc_stats_per_object`, next to the RSS figure, never
  instead of it (R04).
- **`selfcheck`:** one retained 100 MB `bytes` through the RSS estimator, and a 100 MB Rust `Vec`
  through `_alloc_stats`; each must read 100 MB ± 5%.

**Environment.** Every result file records:

- the git commit and the dirty flag (both sides for `compare`);
- the `uv.lock` sha256;
- the Python version, build and free-threaded flag;
- the OS;
- the CPU model, the core counts and the cpufreq governor;
- the event loop;
- the aiogram, pydantic and aiohttp versions;
- the `MANIFEST.toml` sha256, and the id and sha256 of every fixture a case read (a gate workload
  names its gate.toml inputs even when it is `missing`);
- with a native extension: the `Cargo.lock` sha256, `rustc -V`, the maturin version,
  `_core.build_info()` (pyo3, profile, LTO, target), whether it is an `alloc-stats` build, and the
  `RUSTFLAGS` / `CARGO_*` variables.

Local paths are stored relative to the repository, the home directory as `~`.

The file format is JSON with `schema = 1`. `report` refuses any other schema.

## `compare`

- **Trees.** `compare` exports each git ref with `git archive` into `.benchmarks/trees/<sha>`. It
  installs each one with `uv sync --locked --no-dev --all-extras` into `.benchmarks/venvs/<sha>`
  and caches both by sha (`.benchmarks/` is gitignored). No git worktree is created.
- **`WORKTREE`.** `--head WORKTREE` is this checkout as it is, with its current interpreter.
- **The same harness on both sides.** Both sides run *this* checkout's harness and corpus, from a
  temporary copy started with `python -I`. Each side imports its own installed aiogram, so a base
  older than the harness can still be measured.
- **Interleaving.** Each side is one warm worker process. The samples are interleaved:
  A, B, A, B, … for 7 each.

How to read a row:

```
case                     unit   base    head   ratio  Δ median  95% CI (bootstrap)  MWU p  head p5..p95
update.realistic           us  88.94   88.36   0.993     -0.7%      [-9.7%, +8.9%]  0.805  83.61..110.46
```

- **Δ median:** `median(head) / median(base) - 1`. Negative means the head is faster.
- **95% CI:** a percentile bootstrap of that ratio, with 10 000 resamples and a fixed seed. When
  the interval contains 0, the run shows no change.
- **MWU p:** a two-sided Mann-Whitney U test. It is exact for up to 20 samples per side when there are
  no ties, which covers the usual 7 vs 7. Otherwise it uses the normal approximation with tie and
  continuity corrections, for sustained runs and RSS samples.
- **Non-positive base median.** RSS deltas can be 0 or negative. When the base median is 0 or
  less, there is no ratio: the row shows the absolute delta, and the ratio and CI read `n/a`.
- **Unmeasured cases.** A case that was not measured on both sides is still listed, with each
  side's status (`missing`, `unpaired`).
- **Interpreter and loop.** Both sides run the same interpreter and the same event loop. The base
  venv is built on the invoking Python, a different Python on the two sides is an error, and the
  loop that `auto` picks on the first side is required on the second.
- **Thresholds.** `compare` always exits 0. The threshold for each change is in its plan.

Do **not** compare these numbers with the best-of-N `timeit` figures in READMEs, issues or
aiogram_rust. Best-of-N estimates something different from the median of 7. Those figures also
come from another machine and another baseline.

Run `compare --base HEAD --head HEAD` on the same machine first to see that machine's noise. On a
quiet machine the deltas stay within a few percent and the CIs contain 0. A loaded laptop is much
noisier.

## B gate (B-02)

The cases of [`b_gate/gate.toml`](b_gate/gate.toml) (B-00) are registered under the workload ids
(`parse.update.realistic`, `memory.retained.child`, …) by `cases/gate.py`, next to the A-05 cases.
Each calls only the adapter's `GATE` hooks; the hook per metric is listed in `cases/gate.py`.

- **Sides.** `aiogram3.GATE` is the 3.x side of every workload.
  `aiogram4.GATE` starts empty: the spike plans (B-04..B-12) add native hooks as they land. A
  workload whose hook is absent reports `missing`, gated or not, and B-13 treats a gated
  `missing` as a failure. `remount.flat` is native-only, `n/a` on 3.x.
- **Access.** `access.first.*` decode pools of 1 000 objects untimed and time one read of the
  path set per fresh object; `access.warm.*` read each object once untimed, then time the next read.
- **Dispatch (B-12).** [`b_gate/dispatch/`](b_gate/dispatch/__init__.py) builds the router of the
  workload's `routing/*.toml` on the A-06 tag's aiogram on both sides: the tag's venv runs it as
  `aiogram` on pydantic updates, the worktree as `aiogram_tag`, a renamed copy of the tag built
  once under `.benchmarks/scratch/` (needs the tag in git), on native views; the copy gets the
  tag's locked magic-filter (1.0.x, dev-4.x has 2.0) as `magic_filter_tag` (the first build needs
  `uv` and PyPI access). The native side's shims (ABC registration on the tag's types, an `Update`
  subclass with `event_type` / `event`) are process-wide and undone when the case closes. Each timed call dispatches freshly decoded
  updates (decoded untimed, kind `fresh`): one per `position` cell, every event otherwise. The
  outcomes are checked against each event's `expect` before timing.
- **Memory.** `[memory] n` objects per subprocess. The child workloads keep one child of each
  100-update batch: 100 000 batch decodes per subprocess, so their 7 sample pairs run at once
  (RSS is per process).
- **Sustained.** `memory.sustained-gc` runs its gate.toml duration and interval and adds `growth`:
  the least-squares slope of RSS over the last `window_s`, times the window, over the reading at
  its start; `growth_pass` is `growth <= growth_max`, and `monotonic` says whether no reading fell.
- **Results.** `--out auto` writes `results/b-gate-<date>-<platform>.json`, with the gate.toml
  platform name (`macos-arm64`, `linux-x86_64`), not the host name.
- **Frozen baseline.** `run --ref v4-baseline/3.x-optimised --cases gate` on a quiet machine, stored
  as `results/b-gate-baseline-<platform>-<cpXY>.json`. `report <run.json> --baseline <frozen.json>`
  prints the `[protocol.drift]` check of the 3.x side: `ok`, `invalid` (a median more than
  `max_deviation` off the frozen one: re-run), `unchecked` (no measured row to compare) or
  `no-baseline` (no frozen file for that platform × interpreter: record one on that machine and
  commit it before a gated run). Frozen workloads the run did not measure are listed.
- **Native-only rows.** A case that is `n/a` on one side (`remount.flat` on 3.x) is still measured
  on the others, without a comparison row.
- **Ratios.** `report` adds the ratio in the gate's direction (`speedup` = base / head, `slowdown`
  = head / base); it judges nothing (B-13 does).
- **`--rss-jobs N`.** RSS cases start their fresh-subprocess samples in batches of `N` (default: all
  repeats at once). On a small host a 3.x sample of `memory.retained.child` holds about 4 GB, so the
  gate workflow runs it with 2.
- **Judge (B-13).** `judge` reads `results/b-gate-*.json` (or the files given) and writes the verdict
  and the gated rows between the `judge:begin` / `judge:end` markers of `b_gate/RESULT.md`. It
  applies `gate.toml` as written: `compare` documents give the ratios (base = the tag, head = the
  checkout with `_core`), each 3.x median is checked against the frozen baseline of the same
  machine session (`env.boot`), `semantic` documents give the test outcomes. Per platform ×
  interpreter × workload the first valid attempt by creation time is final; an invalid attempt
  (wrong protocol, dirty tree, drift, other measured code than the first gated document) is listed
  with its reason, and after three the cell stays `invalid`. Any valid failing item gives NO-GO;
  otherwise any missing or invalid item gives INCOMPLETE; GO needs every item to pass.
- **Gate workflow.** The *Benchmarks* workflow's `gate` input runs the probe (a tag-vs-tag A/A
  compare per runner), the gated Linux x86_64 runs (per case group one VM: its own frozen baseline,
  then the compare), the semantic ids on cp311 / cp314t, the cost script, or the informational
  interpreters. Each job uploads its documents as an artifact.

## Layout

```
__main__.py              CLI
harness.py               corpus access, case registry, timing loop, statistics, environment, schema
worker.py                the measuring side (in-process for run, a JSON-lines process for compare)
runner.py                run / compare / report, tree export and venvs
memory.py                tracemalloc and RSS probes
adapters/aiogram3.py     everything a case needs from aiogram 3.x, and the 3.x gate hooks
adapters/aiogram4.py     the 3.x functions for the A-05 cases, and the native gate hooks
cases/*.py               one setup per corpus id: returns the body to time
cases/gate.py            one case per gate.toml workload
b_gate/                  the B gate spec (B-00)
results/                 committed result files (A-06)
corpus/                  pinned inputs (A-04)
record/                  trace recorder and redactor (A-04)
```

To add a case, register a setup with `@REGISTRY.case("<corpus id>")` in `cases/`. The setup
receives a `Ctx` (corpus readers that record fixtures, `ctx.adapter`, `ctx.run(coro)` and
`ctx.on_close`) and returns a sync callable or an async function. Call aiogram only through the
adapter.

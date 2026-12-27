# B gate result (B-13)

The binding go/no-go of the model spike (D104, D121), judged by [`gate.toml`](gate.toml) as frozen by B-00. The
block between the `judge` markers is written by `python -m benchmarks judge` from the committed documents in
[`benchmarks/results/`](../results/); everything outside it is hand-written.

> **Round 2 is being measured.** D124 (*Proposed decision entries*) changed what the dispatch workload's native side
> measures, so every gated row is re-measured from that commit. Until its documents are in, this file shows round 1,
> whose documents now sit in [`benchmarks/results/round-1/`](../results/round-1/).

**Round 1 verdict: NO-GO: the gate is not passed; iteration is planned.** `dispatch.routing.52-handlers` fails the gate's
"no slower" rule on every gated platform and interpreter: Linux x86_64 (uvloop) cp313 and cp314, macOS arm64 cp313
and cp314. Every other gated item that was measured validly passes. Five Linux rows stay invalid after three
attempts (*Invalid rows* below); they do not change the verdict.

The verdict is recorded as the judge gives it; the thresholds stay as frozen in `gate.toml`. The plan's NO-GO branch
(revert the spike directories, set the gate-conditional plans `blocked`, re-confirm D1 / D6 / D17) is not taken: the
spike stays in place and the failing rows are worked on until a re-run passes them.

## What failed

"No slower" (B-00): per position × FSM cell, the upper bound of the 95% bootstrap CI of native / 3.x is ≤ 1.05, and
the median of the eight cell ratios is ≤ 1.00.

| platform | interpreter | cells with CI upper > 1.05 | median of cell ratios | worst cell (ratio, CI upper) |
|---|---|---|---|---|
| linux-x86_64 | cp313 | 7 of 8 | 1.0814 | `unhandled, fsm=off`: 1.0889 (1.0956) |
| linux-x86_64 | cp314 | 5 of 8 | 1.0308 | `unhandled, fsm=off`: 1.0674 (1.0842) |
| macos-arm64 | cp313 | 6 of 8 | 1.0498 | `unhandled, fsm=off`: 1.0714 (1.1049) |
| macos-arm64 | cp314 | 6 of 8 | 1.0564 | `unhandled, fsm=on`: 1.1020 (1.1125) |

The `first` cells pass (on Linux cp314 the native side is faster there, 0.94). The slow cells are those where the
update passes many handlers before a match or none (`mid`, `last`, `unhandled`), and the extra cost grows with the
number of handlers passed: about +0.2–0.3 µs per handler on cp313 (≈ +7–9%). Both sides run the tag's 3.x
Dispatcher and filters (B-12), so only the model layer differs. The repeat attempts give the same picture (median of the 8
cell ratios: Linux cp313 1.061, 1.074 and 1.101, Linux cp314 1.027 and 1.045, macOS cp313 1.065 on battery), and the
informational interpreters the same shape (Linux cp311 1.079, cp314t 1.041, cp315 1.053). The tag-vs-tag A/A probe below put no cell's CI upper bound above 1.0275.

A per-call microbenchmark on macOS cp313 (not part of the gate) points at the native side's type check in the tag's
`Command` filter: `isinstance(message, Message)` against the tag's pydantic class takes 288 ns for a native view
(through the benchmark's ABC shim, `benchmarks/b_gate/dispatch/scratch.py`) against 20 ns for a pydantic object,
while a check against the object's own class costs the same on both sides (23.5 ns). With 25 `Command` filters
before `last`, that is about two thirds of the measured gap. A plain `str` getter read costs +9 ns, and
`F.text == …` costs the same on both sides. *Where the dispatch gap comes from* below measures the gap directly.

### Invalid rows

Drift (the 3.x side of a compare against the frozen baseline of the same runner VM) above 10% in each of three
attempts; `remount.flat` needs a document whose drift-checked rows are all valid, so it falls with them.

| platform | interpreter | item | attempts (drift) |
|---|---|---|---|
| linux-x86_64 | cp313 | `access.first.update.realistic` | −17.3%, +40.8%, +22.2% |
| linux-x86_64 | cp313 | `access.first.update.text.small` | −11.0%, +19.8%, other code ¹ |
| linux-x86_64 | cp313 | `remount.flat` | with the rows above |
| linux-x86_64 | cp314 | `access.first.update.text.small` | −33.6%, +19.2% ¹, +38.3% |
| linux-x86_64 | cp314 | `remount.flat` | with the row above |

¹ Run 51865130131 measured commit `217ee3af`, which changed two files of the measured trees (*Deviations*); the
judge rejects all of its rows as "measures other code".

The first-access rows take 0.4–1.6 µs per call and use a fresh object each time; on the shared runners their 3.x
side moved by up to ±40% between a VM's baseline and its compare minutes later, while every other row stayed within
the limit. On macOS the same rows are valid (0.69 and 1.03 against 2.0).

## Where the dispatch gap comes from

`benchmarks/b_gate/attribution.py` (informational, never judged) runs both sides of `dispatch.routing.52-handlers` in
one process through the same tag dispatcher, with the native side set up as the gate's (the tag as `aiogram_tag`, the
ABC shims). It times every cell as the gate's `fresh` kind, with the sides interleaved, and then again with one change
made in memory on both sides. It also counts the attribute reads and `__instancecheck__` calls of one dispatch and
replays those reads on fresh updates. macOS ran on the quiet host; Linux x86_64 ran in GitHub run 52173790120 (one VM
per interpreter: EPYC 9V74 for cp313, Xeon 8370C for cp314). The in-process gap matches the judged one on macOS
(median 1.049 / 1.051 against 1.050 / 1.056). On Linux it lands within ±0.03 of it (1.052 / 1.064 against
1.081 / 1.031), the spread between runner VMs seen before.

| platform | interp. | median of cell ratios: as is / memo shim / own class | `last, fsm=on` gap, µs: as is / memo shim / own class / own class, no handler reads | `__instancecheck__` calls at `last` (native) | reads replayed, µs: 3.x / native | document |
|---|---|---|---|---|---|---|
| linux-x86_64 | cp313 | 1.0520 / 1.0129 / 0.9934 | +13.6 / +5.5 / -0.9 / -2.8 | 27 | 5.34 / 4.40 | `attribution-2026-12-27-linux-x86_64-cp313-52173790120-1.json` |
| linux-x86_64 | cp314 | 1.0635 / 1.0147 / 1.0015 | +23.6 / +5.3 / +1.5 / -1.7 | 27 | 6.45 / 5.26 | `attribution-2026-12-27-linux-x86_64-cp314-52173790120-1.json` |
| macos-arm64 | cp313 | 1.0490 / 1.0095 / 0.9855 | +8.5 / +1.5 / -3.6 / -1.9 | 27 | 3.68 / 2.96 | `attribution-2026-12-27-macos-arm64-cp313.json` |
| macos-arm64 | cp314 | 1.0510 / 1.0110 / 0.9898 | +9.6 / +3.0 / -1.4 / -3.4 | 27 | 3.72 / 2.96 | `attribution-2026-12-27-macos-arm64-cp314.json` |

Per call (3.x → native) and per handler passed:

| platform | interp. | `isinstance(msg, tag Message)` | `isinstance(msg, own class)` | `msg.text` (warm) | `(F.text == …).resolve(msg)` | per-handler slope, ns, fsm on / off: 3.x | native |
|---|---|---|---|---|---|---|---|
| linux-x86_64 | cp313 | 33 → 386 ns | 37 → 38 ns | 29 → 39 ns | 729 → 727 ns | 4443 / 3972 | 4709 / 4285 |
| linux-x86_64 | cp314 | 36 → 602 ns | 38 → 38 ns | 53 → 45 ns | 902 → 898 ns | 5689 / 5173 | 6137 / 5644 |
| macos-arm64 | cp313 | 21 → 314 ns | 24 → 24 ns | 17 → 30 ns | 502 → 501 ns | 2843 / 2541 | 3016 / 2743 |
| macos-arm64 | cp314 | 23 → 361 ns | 25 → 25 ns | 34 → 27 ns | 582 → 580 ns | 3088 / 2854 | 3281 / 3032 |

- **The type check is the gap.** Both sides read the same attributes the same number of times (79 reads at `last`).
  The native side adds 27 `__instancecheck__` calls through the shim: 26 from the tag's `Command` filter
  (`filters/command.py:111`) and one from `UserContextMiddleware` (`dispatcher/middlewares/user_context.py:47`, once
  per update), plus the 26 `__class__` reads they make. Each one costs 310–600 ns, against 21–36 ns for a pydantic
  object's exact-type check. Checking the native class first ("own class", what a 4.x filter runs) removes the whole
  `last, fsm=on` gap on macOS and Linux cp313, and all but 1.5 µs on Linux cp314. The median of the cell ratios drops
  to 0.986–0.993, and to 1.0015 on Linux cp314.
- **A faster shim is not enough.** Memoising the ABC answer per type still costs a Python call per check: the median
  stays at 1.010–1.015.
- **The getters are not the cost.** Replaying every read of a `last` dispatch on fresh updates, first access included,
  is faster on the native side (2.96 against 3.68 µs on macOS cp313, 4.40 against 5.34 µs on Linux cp313). Dropping
  the matched handler's own reads (`text`, `from_user.id`, `chat.id`, the first entity) moves the gap by 0.6–3 µs:
  within the run-to-run spread on macOS, and up to 3 µs on Linux cp314, where it is the first access of the nested
  objects.
- **What is left on Linux cp314** after the own-class check (+1.5 µs at `last`): the `UserContextMiddleware` check and
  the first access of the handler's nested objects.

## How it was run

| | Linux x86_64 (gated) | macOS arm64 (gated) |
|---|---|---|
| Host | GitHub Actions `ubuntu-latest`, 4 vCPU (AMD EPYC 7763 / 9V45 / 9V74, Intel Xeon 8573C / 6975P by runner), 16 GB | Apple M2 Pro (6P + 4E), 32 GB, macOS 27.0.1, AC power, Low Power Mode off |
| Loop | uvloop 0.23.0 | `auto` (uvloop 0.23.0) |
| Interpreters | CPython 3.13.x, 3.14.x (uv) | CPython 3.13.7, 3.14.2 (uv) |
| Build | release, thin LTO, pyo3 0.30.1, `alloc-stats` | same |
| 3.x side | `v4-baseline/3.x-optimised` (`e3795187`) | same |
| Frozen baseline | one per runner VM and case group, recorded on it right before its compare | `b-gate-baseline-macos-arm64-cp313.json`, `…-cp314.json` (B-13, AC power) |

- Judge: `benchmarks/judge.py` at `a50f0b28`, committed before the first gated compare. The review fixes of
  `055bc9f6` make its validity rules stricter (a commit git cannot resolve, a baseline of another machine session)
  and add `.cargo/config.toml` (unchanged since `78ef6a5d`) to the measured trees; the judge block is the same
  before and after them.
- Measured code: every gated document measures the git trees of the judge's `SOURCES` at `78ef6a5d` (the first
  gated document); later commits that keep those trees (`a19e206c`, and every commit from `aee334a3` on) count as
  the same code, `217ee3af` does not.
- Semantic ids: cp311 and cp314t (`PYTHON_GIL=0`) on both gated platforms.
- Each gated compare: `compare --base v4-baseline/3.x-optimised --head WORKTREE --cases <gate or a group>`, median of
  7, GC off, interleaved, warm-up of 20 round-trips.

### Deviations from the plan

- **Linux x86_64 hosts.** The plan names the A-05 reference hosts, and none exists for Linux x86_64. The gated Linux
  runs use GitHub Actions `ubuntu-latest` runners: one VM per case group, which records its own frozen 3.x baseline
  of that group and then runs the compare, so the drift check compares two runs on the same machine. A runner is a
  shared VM, so the tag-vs-tag A/A probe below was run first.
- **`compare` + `judge` instead of `run` + `report`.** `compare` measures both sides interleaved in one session
  (the protocol's A/B rule); `judge` applies `gate.toml` (see `benchmarks/README.md`, *Judge*).
- **Attempts.** The first valid attempt per platform × interpreter × workload is final; an invalid one (drift,
  protocol, tree) is kept and listed in the judge block; three invalid attempts stop a cell. Every attempt is
  committed, including the ones after a final result.
- **Semantic results** are `semantic --out` JSON documents (outcome per test id plus the environment), not JUnit files.
- **`--rss-jobs`.** RSS samples start in batches (2 for `memory.retained.child`, 4 for the smaller children) so a
  3.x sample of about 4 GB fits the runner's 16 GB.
- **macOS baselines re-recorded.** The B-02 file named `…-cp314.json` holds a free-threaded 3.14 run; it is now
  `…-cp314t.json` (bytes unchanged). B-13 first recorded a GIL cp314 baseline and a cp313 dispatch supplement, then
  found that they and the B-02 cp313 file were recorded fully or partly on battery, where this Mac runs with Low
  Power Mode on and every timing is about 1.45× slower: its AC compares drifted about −30% from them. Both gated
  baselines were recorded again on AC power; the replaced files are in `benchmarks/results/superseded/`, bytes
  unchanged, and the judge does not read them. The first macOS cp313 compare (12-10, partly on battery) is judged
  against the AC baseline like any attempt: its timing rows are invalid by drift.
- **Run 51865130131 measured other code.** Two harness fixes (`benchmarks/runner.py`: fresh mtimes for the copied
  side tree; `benchmarks/b_gate/dispatch/scratch.py`: copied, not hardlinked, scratch installs) changed files of the
  judge's measured trees in `217ee3af`. The run measured there is kept and judged invalid; `aee334a3` restored both
  files byte for byte, and the fixes moved outside the measured trees: the gate workflow sets `UV_LINK_MODE=copy`,
  and the macOS runs set `TMPDIR` to a directory macOS's daily temp cleanup does not touch.
- **Pauses.** macOS timing was paused twice (a power cut, and the CPU needed for another build); the run in progress
  was stopped without a document and recorded again from the start.

### A/A probe (Linux x86_64)

`compare --base <tag> --head <tag>` of the dispatch and encode workloads on three runners
(`benchmarks/results/probe/`). Ratio = head / base, with the upper bound of its 95% CI.

| cell | vm1 | vm2 | vm3 |
|---|---|---|---|
| `dispatch.routing.52-handlers[position=first,fsm=on]` | 1.0063 (1.0227) | 0.9721 (0.9794) | 0.9703 (1.0101) |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | 0.9952 (1.0275) | 0.9746 (0.9785) | 0.9696 (0.9844) |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | 1.0029 (1.0070) | 0.9728 (0.9775) | 0.9770 (0.9857) |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | 0.9991 (1.0030) | 0.9783 (0.9832) | 0.9702 (0.9817) |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | 0.9943 (1.0015) | 0.9767 (0.9806) | 0.9672 (0.9784) |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | 1.0007 (1.0047) | 0.9826 (0.9872) | 0.9651 (0.9789) |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | 0.9961 (1.0036) | 0.9868 (1.0108) | 0.9784 (0.9916) |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | 0.9999 (1.0068) | 0.9801 (0.9876) | 0.9671 (0.9814) |
| `encode.request.sendMessage.plain` | 1.0017 (1.0069) | 0.9959 (1.0096) | 0.9709 (0.9736) |
| `encode.request.sendMessage.defaults` | 0.9881 (0.9955) | 0.9982 (1.0071) | 0.9747 (0.9843) |
| dispatch median | 0.9995 | 0.9775 | 0.9699 |

One `memory.retained.child` RSS sample pair took 17.5–22.3 min of wall time, with a 4.1 GB peak.

## Informational runs

Not gated (gate.toml `informational`): the other interpreters, linux-arm64, the non-gated workloads and the build
cost. Every row is in the judge block (*Informational*); the dispatch workload, the one that fails the gate, in short:

| platform | interpreter | cells with CI upper > 1.05 | median of cell ratios | `first, fsm=on` | worst cell (ratio, CI upper) | document |
|---|---|---|---|---|---|---|
| linux-arm64 | cp313 | 7 of 8 | 1.0517 | 1.0253 | `unhandled, fsm=off`: 1.0736 (1.1002) | `b-gate-2026-12-27-linux-arm64-cp313.json` |
| linux-arm64 | cp314 | 4 of 8 | 1.0448 | 0.9886 | `mid, fsm=on`: 1.0594 (1.0650) | `b-gate-2026-12-27-linux-arm64-cp314.json` |
| linux-x86_64 | cp311 | 6 of 8 | 1.0792 | 0.9879 | `unhandled, fsm=off`: 1.1249 (1.1356) | `b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json` |
| linux-x86_64 | cp314t | 6 of 8 | 1.0409 | 1.0021 | `last, fsm=on`: 1.0776 (1.0923) | `b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json` |
| linux-x86_64 | cp315 | 6 of 8 | 1.0533 | 0.9888 | `unhandled, fsm=off`: 1.0659 (1.0701) | `b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json` |
| macos-arm64 | cp311 | 6 of 8 | 1.0537 | 1.0082 | `unhandled, fsm=off`: 1.0823 (1.1111) | `b-gate-2026-12-27-macos-arm64-cp311.json` |
| macos-arm64 | cp314t | 5 of 8 | 1.0469 | 0.9867 | `mid, fsm=off`: 1.0743 (1.0869) | `b-gate-2026-12-27-macos-arm64-cp314t.json` |
| macos-arm64 | cp315 | 4 of 8 | 1.0333 | 0.9849 | `mid, fsm=off`: 1.0576 (1.0624) | `b-gate-2026-12-27-macos-arm64-cp315.json` |

linux-arm64 ran in an OrbStack Linux VM on the macOS host (10 vCPUs, shared with other containers), from a clean
clone at `24dd0e2e`; its absolute times are not those of a native arm64 Linux host, and its frozen baselines are the
B-02 ones (2026-11-29).

Cost (`benchmarks/b_gate/cost.py`, last tables of the judge block): until `6dfb5c5c` the script looked for the
codegen-unit objects under the wrong file name, so the Linux cost documents and the first macOS one read 0 units;
`b-gate-2026-12-27-macos-arm64-cp313-cost-2.json`, measured after the fix, reads 16 units of 3.28 MB in total, the largest 320 kB.
The "_core import footprint" includes the Python modules the extension loads at init (the `aiogram` package and
pydantic, about 1,100 modules), not the extension alone.

<!-- judge:begin -->
<!-- generated by `python -m benchmarks judge`; edit outside the markers -->

**Verdict: NO-GO** (91 pass, 28 fail, 5 invalid or incomplete, of 124 gated items). Judge: `055bc9f6`.

### Gated items

| platform | interp. | item | rule | value | 3.x median (p5..p95) | native median (p5..p95) | unit | memory (3.x / native) | status | source |
|---|---|---|---|---|---|---|---|---|---|---|
| linux-x86_64 | cp313 | `parse.update.realistic` | speedup >= 3.0 | 5.3987 | 54.411 (53.946..60.640) | 10.079 (9.966..10.209) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `parse.update.text.small` | speedup >= 3.0 | 5.8094 | 11.299 (11.108..11.713) | 1.945 (1.876..1.974) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 5.9331 | 4,289.503 (4,196.413..4,391.780) | 722.982 (711.737..758.139) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `parse.response.sendMessage` | speedup >= 3.0 | 7.1892 | 10.479 (10.345..10.734) | 1.458 (1.432..1.542) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `access.first.update.realistic` | slowdown <= 2.0 |  |  |  |  |  | **invalid**: 3 invalid attempt(s): stop, 3 reached |  |
| linux-x86_64 | cp313 | `access.first.update.text.small` | slowdown <= 2.0 |  |  |  |  |  | **invalid**: 3 invalid attempt(s): stop, 3 reached |  |
| linux-x86_64 | cp313 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.2248 | 3.301 (3.093..3.869) | 0.742 (0.686..0.780) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.6578 | 0.756 (0.635..0.927) | 0.497 (0.490..0.504) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `memory.retained.untouched` | speedup >= 4.0 | 5.0479 | 41,583 (41,582..41,586) | 8,238 (8,237..8,239) | B | tracemalloc 40,270 / tracemalloc 859, alloc_stats 6,430 | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json |
| linux-x86_64 | cp313 | `memory.retained.typical-access` | speedup >= 4.0 | 4.3891 | 41,582 (41,581..41,585) | 9,474 (9,473..9,475) | B | tracemalloc 40,270 / tracemalloc 1,857, alloc_stats 6,542 | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json |
| linux-x86_64 | cp313 | `memory.retained.child` | speedup >= 4.0 | 4.7263 | 41,048 (41,018..41,116) | 8,685 (8,683..8,691) | B | tracemalloc 103,001 / tracemalloc 272, alloc_stats 6,494 | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-child-48379919772-1.json |
| linux-x86_64 | cp313 | `memory.sustained-gc` | growth <= 0.05 | 0.0000 | 55.665 (53.070..56.937) | 10.236 (10.059..10.417) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0315 | 25.615 (24.979..26.309) | 25.822 (25.066..28.337) | us |  | **pass**: ratio 1.0081 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0547 | 19.835 (19.221..20.607) | 20.326 (20.181..20.801) | us |  | **fail**: ratio 1.0248 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0827 | 114.964 (113.547..129.175) | 122.450 (119.030..132.245) | us |  | **fail**: ratio 1.0651 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.1203 | 96.855 (95.040..97.722) | 105.291 (102.962..107.420) | us |  | **fail**: ratio 1.0871 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0985 | 186.180 (183.300..225.085) | 200.750 (194.477..203.090) | us |  | **fail**: ratio 1.0783 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.1248 | 163.323 (159.836..175.037) | 177.720 (174.872..197.270) | us |  | **fail**: ratio 1.0882 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.1115 | 180.593 (179.403..182.101) | 195.850 (193.954..201.605) | us |  | **fail**: ratio 1.0845 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0956 | 160.128 (159.101..167.950) | 174.370 (172.793..175.787) | us |  | **fail**: ratio 1.0889 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0814 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| linux-x86_64 | cp313 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0517 | 7.258 (7.206..7.373) | 0.372 (0.371..0.376) | us |  | **pass**: ratio 0.0512 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0512 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp313 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0352 | 13.527 (13.470..16.766) | 0.474 (0.467..0.479) | us |  | **pass**: ratio 0.0350 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json |
| linux-x86_64 | cp313 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0350 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp313 | `remount.flat` | native-flat <= 1.25 |  |  |  |  |  | **invalid**: 3 invalid attempt(s): stop, 3 reached |  |
| linux-x86_64 | cp314 | `parse.update.realistic` | speedup >= 3.0 | 5.3912 | 55.379 (54.890..55.822) | 10.272 (10.251..11.145) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `parse.update.text.small` | speedup >= 3.0 | 6.0555 | 11.404 (11.343..11.571) | 1.883 (1.877..1.943) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 6.0434 | 4,402.890 (4,366.237..4,577.775) | 728.543 (725.887..732.940) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `parse.response.sendMessage` | speedup >= 3.0 | 7.2765 | 10.834 (10.755..11.811) | 1.489 (1.487..1.500) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `access.first.update.realistic` | slowdown <= 2.0 | 0.3807 | 3.774 (3.698..3.897) | 1.436 (1.350..1.453) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `access.first.update.text.small` | slowdown <= 2.0 |  |  |  |  |  | **invalid**: 3 invalid attempt(s): stop, 3 reached |  |
| linux-x86_64 | cp314 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.3113 | 3.638 (3.411..3.725) | 1.133 (1.078..1.250) | us |  | **pass** | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json |
| linux-x86_64 | cp314 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.7470 | 1.004 (0.957..1.034) | 0.750 (0.744..0.753) | us |  | **pass** | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json |
| linux-x86_64 | cp314 | `memory.retained.untouched` | speedup >= 4.0 | 5.1051 | 42,048 (42,047..42,051) | 8,236 (8,235..8,238) | B | tracemalloc 41,054 / tracemalloc 875, alloc_stats 6,430 | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json |
| linux-x86_64 | cp314 | `memory.retained.typical-access` | speedup >= 4.0 | 4.4388 | 42,050 (42,046..42,051) | 9,473 (9,470..9,475) | B | tracemalloc 41,118 / tracemalloc 2,009, alloc_stats 6,542 | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json |
| linux-x86_64 | cp314 | `memory.retained.child` | speedup >= 4.0 | 4.7795 | 41,514 (41,372..41,616) | 8,686 (8,680..8,691) | B | tracemalloc 107,592 / tracemalloc 352, alloc_stats 6,494 | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-child-48379919772-1.json |
| linux-x86_64 | cp314 | `memory.sustained-gc` | growth <= 0.05 | 0.0000 | 53.314 (52.651..54.928) | 9.918 (9.756..10.041) | us |  | **pass** | b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9782 | 30.219 (29.161..30.785) | 28.299 (27.570..28.801) | us |  | **pass**: ratio 0.9365 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9755 | 22.433 (21.840..23.658) | 21.000 (20.137..21.391) | us |  | **pass**: ratio 0.9361 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0547 | 126.266 (124.267..128.428) | 129.451 (128.954..132.364) | us |  | **fail**: ratio 1.0252 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0404 | 106.891 (106.358..107.408) | 110.781 (110.151..111.036) | us |  | **pass**: ratio 1.0364 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0608 | 200.637 (199.921..203.701) | 212.098 (211.671..213.918) | us |  | **fail**: ratio 1.0571 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.1028 | 176.840 (165.615..177.426) | 179.845 (174.632..184.698) | us |  | **fail**: ratio 1.0170 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0554 | 185.735 (185.143..187.183) | 195.470 (194.436..205.119) | us |  | **fail**: ratio 1.0524 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0842 | 162.947 (160.892..164.603) | 173.922 (172.207..176.986) | us |  | **fail**: ratio 1.0674 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0308 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| linux-x86_64 | cp314 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0537 | 7.153 (7.130..7.264) | 0.383 (0.377..0.386) | us |  | **pass**: ratio 0.0536 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0536 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp314 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0364 | 13.957 (13.866..14.402) | 0.505 (0.500..0.552) | us |  | **pass**: ratio 0.0362 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json |
| linux-x86_64 | cp314 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0362 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp314 | `remount.flat` | native-flat <= 1.25 |  |  |  |  |  | **invalid**: 3 invalid attempt(s): stop, 3 reached |  |
| macos-arm64 | cp313 | `parse.update.realistic` | speedup >= 3.0 | 6.9021 | 54.907 (54.358..56.190) | 7.955 (7.921..8.472) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.update.text.small` | speedup >= 3.0 | 7.6889 | 11.922 (11.695..12.205) | 1.551 (1.543..1.637) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 7.1162 | 3,820.796 (3,797.098..3,974.545) | 536.914 (533.723..548.766) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.response.sendMessage` | speedup >= 3.0 | 9.3087 | 11.450 (11.403..11.825) | 1.230 (1.224..1.276) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.first.update.realistic` | slowdown <= 2.0 | 0.6891 | 1.567 (1.538..1.634) | 1.080 (1.070..1.111) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.first.update.text.small` | slowdown <= 2.0 | 1.0250 | 0.650 (0.633..0.688) | 0.666 (0.656..0.677) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.4786 | 1.563 (1.471..1.710) | 0.748 (0.737..0.759) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.8394 | 0.633 (0.602..0.670) | 0.531 (0.528..0.548) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.untouched` | speedup >= 4.0 | 5.2025 | 43,378 (43,373..43,388) | 8,338 (8,336..8,341) | B | tracemalloc 40,270 / tracemalloc 859, alloc_stats 6,430 | **pass** | b-gate-2026-12-10-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.typical-access` | speedup >= 4.0 | 4.5366 | 43,375 (43,372..43,380) | 9,561 (9,554..9,564) | B | tracemalloc 40,270 / tracemalloc 1,857, alloc_stats 6,542 | **pass** | b-gate-2026-12-10-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.child` | speedup >= 4.0 | 5.4823 | 41,925 (41,922..41,930) | 7,647 (7,645..7,650) | B | tracemalloc 102,826 / tracemalloc 272, alloc_stats 6,494 | **pass** | b-gate-2026-12-10-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.sustained-gc` | growth <= 0.05 | 0.0002 | 55.338 (54.997..55.602) | 8.254 (8.229..8.294) | us |  | **pass** | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0410 | 25.496 (24.860..25.895) | 25.414 (25.381..26.317) | us |  | **pass**: ratio 0.9968 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0405 | 19.108 (19.078..19.888) | 19.537 (19.457..20.399) | us |  | **pass**: ratio 1.0225 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0796 | 106.023 (105.528..109.086) | 110.522 (110.341..114.354) | us |  | **fail**: ratio 1.0424 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0795 | 91.503 (91.291..93.396) | 96.807 (96.741..99.526) | us |  | **fail**: ratio 1.0580 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0903 | 173.767 (172.141..177.745) | 184.241 (182.003..189.605) | us |  | **fail**: ratio 1.0603 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0850 | 151.682 (151.264..155.763) | 160.326 (160.277..168.642) | us |  | **fail**: ratio 1.0570 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0873 | 169.387 (166.944..170.506) | 176.596 (176.224..183.090) | us |  | **fail**: ratio 1.0426 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.1049 | 146.554 (146.043..151.332) | 157.023 (156.065..162.410) | us |  | **fail**: ratio 1.0714 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0498 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| macos-arm64 | cp313 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0643 | 7.734 (7.553..7.813) | 0.482 (0.481..0.492) | us |  | **pass**: ratio 0.0624 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0624 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp313 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0425 | 13.942 (13.856..14.421) | 0.586 (0.569..0.592) | us |  | **pass**: ratio 0.0420 | b-gate-2026-12-14-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0420 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp313 | `remount.flat` | native-flat <= 1.25 | 0.9993 | 0.138 (0.137..0.140) | 0.137 (0.137..0.140) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp313.json |
| macos-arm64 | cp314 | `parse.update.realistic` | speedup >= 3.0 | 7.2346 | 58.283 (58.033..58.322) | 8.056 (7.988..8.158) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `parse.update.text.small` | speedup >= 3.0 | 7.8036 | 12.448 (12.286..12.725) | 1.595 (1.574..1.649) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 7.5755 | 4,031.956 (4,027.174..4,041.665) | 532.236 (523.429..547.065) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `parse.response.sendMessage` | speedup >= 3.0 | 9.6134 | 11.847 (11.731..11.975) | 1.232 (1.229..1.245) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `access.first.update.realistic` | slowdown <= 2.0 | 0.7519 | 1.575 (1.528..1.606) | 1.184 (1.171..1.218) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `access.first.update.text.small` | slowdown <= 2.0 | 0.9607 | 0.774 (0.767..0.798) | 0.743 (0.723..0.770) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.4962 | 1.578 (1.538..1.598) | 0.783 (0.781..0.797) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.7386 | 0.771 (0.759..0.773) | 0.569 (0.568..0.575) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `memory.retained.untouched` | speedup >= 4.0 | 5.2583 | 43,840 (43,837..43,846) | 8,337 (8,335..8,342) | B | tracemalloc 41,022 / tracemalloc 875, alloc_stats 6,430 | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `memory.retained.typical-access` | speedup >= 4.0 | 4.5850 | 43,841 (43,836..43,842) | 9,562 (9,559..9,563) | B | tracemalloc 41,118 / tracemalloc 2,009, alloc_stats 6,542 | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `memory.retained.child` | speedup >= 4.0 | 5.5421 | 42,377 (42,375..42,386) | 7,646 (7,641..7,649) | B | tracemalloc 107,527 / tracemalloc 352, alloc_stats 6,494 | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `memory.sustained-gc` | growth <= 0.05 | 0.0002 | 58.141 (57.962..58.552) | 8.284 (8.268..8.324) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0480 | 28.109 (27.919..29.513) | 28.587 (28.413..29.520) | us |  | **pass**: ratio 1.0170 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0106 | 22.145 (21.851..23.262) | 22.042 (21.974..22.763) | us |  | **pass**: ratio 0.9954 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0646 | 116.566 (116.047..117.241) | 123.737 (123.445..124.141) | us |  | **fail**: ratio 1.0615 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0798 | 104.033 (102.359..105.784) | 109.125 (107.514..110.887) | us |  | **fail**: ratio 1.0489 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0924 | 189.336 (189.065..190.008) | 203.891 (202.276..212.086) | us |  | **fail**: ratio 1.0769 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0787 | 170.531 (170.344..173.076) | 179.525 (178.673..183.915) | us |  | **fail**: ratio 1.0527 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.1125 | 184.067 (183.831..184.920) | 202.846 (197.087..207.076) | us |  | **fail**: ratio 1.1020 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0820 | 165.344 (164.241..169.127) | 175.283 (173.968..178.693) | us |  | **fail**: ratio 1.0601 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0564 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| macos-arm64 | cp314 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0626 | 7.884 (7.752..8.007) | 0.485 (0.483..0.493) | us |  | **pass**: ratio 0.0615 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0615 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp314 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0403 | 14.549 (14.494..14.665) | 0.577 (0.577..0.592) | us |  | **pass**: ratio 0.0397 | b-gate-2026-12-26-macos-arm64-cp314.json |
| macos-arm64 | cp314 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0397 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp314 | `remount.flat` | native-flat <= 1.25 | 1.0839 | 0.144 (0.144..0.146) | 0.157 (0.153..0.158) | us |  | **pass** | b-gate-2026-12-26-macos-arm64-cp314.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-macos-arm64-cp314t-semantic.json |

### Attempts not used

| item | platform | interp. | file | why |
|---|---|---|---|---|
| `parse.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `parse.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `access.first.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | invalid: drift -17.3% |
| `access.first.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | invalid: drift +40.8% |
| `access.first.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3; drift +22.2% |
| `access.first.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: 3 invalid attempts reached |
| `access.first.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | invalid: drift -11.0% |
| `access.first.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | invalid: drift +19.8% |
| `access.first.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3 |
| `access.first.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: 3 invalid attempts reached |
| `access.warm.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `access.warm.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `access.warm.update.realistic` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `access.warm.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `access.warm.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `access.warm.update.text.small` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `memory.retained.untouched` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | ignored: after a valid attempt |
| `memory.retained.untouched` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.untouched` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | ignored: after a valid attempt |
| `memory.retained.child` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-child-49189442383-1.json | ignored: after a valid attempt |
| `memory.retained.child` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-child-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.child` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-child-51964981184-1.json | ignored: after a valid attempt |
| `memory.sustained-gc` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | ignored: after a valid attempt |
| `memory.sustained-gc` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.sustained-gc` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: after a valid attempt |
| `remount.flat` | linux-x86_64 | cp313 | b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | invalid: no valid drift-checked row in its document |
| `remount.flat` | linux-x86_64 | cp313 | b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | invalid: no valid drift-checked row in its document |
| `remount.flat` | linux-x86_64 | cp313 | b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3 |
| `remount.flat` | linux-x86_64 | cp313 | b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | ignored: 3 invalid attempts reached |
| `parse.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `access.first.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `access.first.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `access.first.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | invalid: drift -33.6% |
| `access.first.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3; drift +19.2% |
| `access.first.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | invalid: drift +38.3% |
| `access.warm.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | invalid: drift -11.1% |
| `access.warm.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3 |
| `access.warm.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | invalid: drift -42.8% |
| `access.warm.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3; drift +48.6% |
| `memory.retained.untouched` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.untouched` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | ignored: after a valid attempt |
| `memory.retained.child` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-child-51865130131-1.json | ignored: after a valid attempt |
| `memory.retained.child` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-child-51964981184-1.json | ignored: after a valid attempt |
| `memory.sustained-gc` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | ignored: after a valid attempt |
| `memory.sustained-gc` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | ignored: after a valid attempt |
| `remount.flat` | linux-x86_64 | cp314 | b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | invalid: no valid drift-checked row in its document |
| `remount.flat` | linux-x86_64 | cp314 | b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | invalid: measures other code than 78ef6a5df3 |
| `remount.flat` | linux-x86_64 | cp314 | b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | invalid: no valid drift-checked row in its document |
| `parse.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +48.7% |
| `parse.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +48.4% |
| `parse.response.getUpdates.100.spike` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +50.7% |
| `parse.response.sendMessage` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +46.6% |
| `access.first.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +62.9% |
| `access.first.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +64.6% |
| `access.first.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-14-macos-arm64-cp313.json | invalid: drift +10.4% |
| `access.warm.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +47.2% |
| `access.warm.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +71.9% |
| `memory.retained.untouched` | macos-arm64 | cp313 | b-gate-2026-12-14-macos-arm64-cp313.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | macos-arm64 | cp313 | b-gate-2026-12-14-macos-arm64-cp313.json | ignored: after a valid attempt |
| `memory.retained.child` | macos-arm64 | cp313 | b-gate-2026-12-14-macos-arm64-cp313.json | ignored: after a valid attempt |
| `memory.sustained-gc` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +66.8% |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +140.0% |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +296.0% |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +101.4% |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +48.2% |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +133.1% |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +105.8% |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +85.4% |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +91.7% |
| `encode.request.sendMessage.plain` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +102.5% |
| `encode.request.sendMessage.defaults` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: drift +100.9% |
| `remount.flat` | macos-arm64 | cp313 | b-gate-2026-12-10-macos-arm64-cp313.json | invalid: no valid drift-checked row in its document |
| `remount.flat` | macos-arm64 | cp313 | b-gate-2026-12-14-macos-arm64-cp313.json | invalid: no valid drift-checked row in its document |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp311 | b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp311 | b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp311 | b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp314t | b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp314t | b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | linux-x86_64 | cp314t | b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp311 | b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp311 | b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp311 | b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp314t | b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp314t | b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | linux-x86_64 | cp314t | b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp311 | b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp311 | b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp311 | b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp314t | b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp314t | b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | linux-x86_64 | cp314t | b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp311 | b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp311 | b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp311 | b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp314t | b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp314t | b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | linux-x86_64 | cp314t | b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp311 | b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp311 | b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp311 | b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp314t | b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp314t | b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | ignored: after a valid attempt |
| `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | linux-x86_64 | cp314t | b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | ignored: after a valid attempt |

### Run records

| file | kind | platform | interp. | created | CPU | load (start / end) |
|---|---|---|---|---|---|---|
| b-gate-baseline-macos-arm64-cp314t.json | frozen | macos-arm64 | cp314t | 2026-11-29T01:57:25+00:00 | Apple M2 Pro |  /  |
| b-gate-baseline-linux-arm64-cp313.json | frozen | linux-arm64 | cp313 | 2026-11-29T02:58:44+00:00 | None |  /  |
| b-gate-baseline-linux-arm64-cp314.json | frozen | linux-arm64 | cp314 | 2026-11-29T04:28:40+00:00 | None |  /  |
| b-gate-baseline-linux-x86_64-cp314-memory-48379919772-1.json | frozen | linux-x86_64 | cp314 | 2026-12-09T18:57:25+00:00 | AMD EPYC 9V45 96-Core Processor | [0.9, 0.26, 0.09] / [1.07, 1.12, 0.91] |
| b-gate-baseline-linux-x86_64-cp314-child-48379919772-1.json | frozen | linux-x86_64 | cp314 | 2026-12-09T18:57:30+00:00 | AMD EPYC 9V45 96-Core Processor | [1.79, 0.43, 0.14] / [1.25, 1.3, 1.58] |
| b-gate-baseline-linux-x86_64-cp313-memory-48379919772-1.json | frozen | linux-x86_64 | cp313 | 2026-12-09T18:57:31+00:00 | AMD EPYC 9V45 96-Core Processor | [1.63, 0.43, 0.14] / [1.07, 1.12, 1.0] |
| b-gate-baseline-linux-x86_64-cp313-timing-48379919772-1.json | frozen | linux-x86_64 | cp313 | 2026-12-09T18:57:32+00:00 | AMD EPYC 9V45 96-Core Processor | [2.21, 0.56, 0.19] / [1.17, 0.86, 0.39] |
| b-gate-baseline-linux-x86_64-cp314-child-small-48379919772-1.json | frozen | linux-x86_64 | cp314 | 2026-12-09T18:57:33+00:00 | AMD EPYC 9V74 80-Core Processor | [2.37, 0.66, 0.23] / [1.95, 2.45, 3.27] |
| b-gate-baseline-linux-x86_64-cp314-timing-48379919772-1.json | frozen | linux-x86_64 | cp314 | 2026-12-09T18:57:34+00:00 | AMD EPYC 9V45 96-Core Processor | [1.89, 0.51, 0.17] / [1.13, 0.8, 0.36] |
| b-gate-baseline-linux-x86_64-cp313-child-small-48379919772-1.json | frozen | linux-x86_64 | cp313 | 2026-12-09T18:57:41+00:00 | Intel(R) Xeon(R) 6973P-C | [2.03, 0.57, 0.2] / [1.7, 2.5, 3.36] |
| b-gate-baseline-linux-x86_64-cp313-child-48379919772-1.json | frozen | linux-x86_64 | cp313 | 2026-12-09T18:57:45+00:00 | AMD EPYC 9V74 80-Core Processor | [2.94, 0.83, 0.28] / [1.09, 1.14, 1.41] |
| b-gate-baseline-linux-x86_64-cp313-timing-49189442383-1.json | frozen | linux-x86_64 | cp313 | 2026-12-14T01:07:21+00:00 | AMD EPYC 9V45 96-Core Processor | [1.29, 0.36, 0.12] / [1.05, 0.76, 0.35] |
| b-gate-baseline-linux-x86_64-cp313-memory-49189442383-1.json | frozen | linux-x86_64 | cp313 | 2026-12-14T01:07:35+00:00 | AMD EPYC 7763 64-Core Processor | [2.67, 0.79, 0.27] / [1.2, 1.2, 1.07] |
| b-gate-baseline-linux-x86_64-cp313-child-small-49189442383-1.json | frozen | linux-x86_64 | cp313 | 2026-12-14T01:07:36+00:00 | Intel(R) Xeon(R) 6975P-C | [1.84, 0.62, 0.22] / [1.87, 2.43, 3.22] |
| b-gate-baseline-linux-x86_64-cp313-child-49189442383-1.json | frozen | linux-x86_64 | cp313 | 2026-12-14T01:07:42+00:00 | AMD EPYC 7763 64-Core Processor | [2.02, 0.66, 0.26] / [1.34, 1.26, 1.46] |
| b-gate-baseline-linux-x86_64-cp314-child-small-51865130131-1.json | frozen | linux-x86_64 | cp314 | 2026-12-25T23:37:04+00:00 | AMD EPYC 9V74 80-Core Processor | [2.16, 0.55, 0.19] / [1.57, 2.44, 3.36] |
| b-gate-baseline-linux-x86_64-cp314-timing-51865130131-1.json | frozen | linux-x86_64 | cp314 | 2026-12-25T23:37:04+00:00 | AMD EPYC 9V45 96-Core Processor | [1.75, 0.51, 0.18] / [1.16, 0.85, 0.38] |
| b-gate-baseline-linux-x86_64-cp313-memory-51865130131-1.json | frozen | linux-x86_64 | cp313 | 2026-12-25T23:37:05+00:00 | Intel(R) Xeon(R) 6973P-C | [1.14, 0.3, 0.1] / [1.06, 1.12, 0.96] |
| b-gate-baseline-linux-x86_64-cp314-child-51865130131-1.json | frozen | linux-x86_64 | cp314 | 2026-12-25T23:37:06+00:00 | AMD EPYC 9V45 96-Core Processor | [1.26, 0.33, 0.11] / [1.22, 1.27, 1.55] |
| b-gate-baseline-linux-x86_64-cp313-child-small-51865130131-1.json | frozen | linux-x86_64 | cp313 | 2026-12-25T23:37:13+00:00 | AMD EPYC 9V74 80-Core Processor | [2.15, 0.68, 0.24] / [1.66, 2.38, 3.17] |
| b-gate-baseline-linux-x86_64-cp314-memory-51865130131-1.json | frozen | linux-x86_64 | cp314 | 2026-12-25T23:37:14+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | [4.12, 1.25, 0.44] / [1.21, 1.19, 1.02] |
| b-gate-baseline-linux-x86_64-cp313-child-51865130131-1.json | frozen | linux-x86_64 | cp313 | 2026-12-25T23:37:18+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | [2.08, 0.62, 0.22] / [1.18, 1.19, 1.45] |
| b-gate-baseline-linux-x86_64-cp313-timing-51865130131-1.json | frozen | linux-x86_64 | cp313 | 2026-12-25T23:37:21+00:00 | Intel(R) Xeon(R) 6975P-C | [1.39, 0.62, 0.27] / [1.0, 0.87, 0.48] |
| b-gate-baseline-linux-x86_64-cp314-child-51964981184-1.json | frozen | linux-x86_64 | cp314 | 2026-12-26T15:02:04+00:00 | AMD EPYC 9V45 96-Core Processor | [1.41, 0.43, 0.16] / [1.06, 1.25, 1.56] |
| b-gate-baseline-linux-x86_64-cp313-child-51964981184-1.json | frozen | linux-x86_64 | cp313 | 2026-12-26T15:02:05+00:00 | AMD EPYC 9V45 96-Core Processor | [1.61, 0.43, 0.14] / [1.07, 1.19, 1.5] |
| b-gate-baseline-linux-x86_64-cp314-timing-51964981184-1.json | frozen | linux-x86_64 | cp314 | 2026-12-26T15:02:13+00:00 | AMD EPYC 9V74 80-Core Processor | [2.43, 0.72, 0.27] / [1.17, 0.98, 0.48] |
| b-gate-baseline-linux-x86_64-cp314-child-small-51964981184-1.json | frozen | linux-x86_64 | cp314 | 2026-12-26T15:02:16+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [2.34, 0.63, 0.22] / [1.73, 2.5, 3.36] |
| b-gate-baseline-linux-x86_64-cp314-memory-51964981184-1.json | frozen | linux-x86_64 | cp314 | 2026-12-26T15:02:17+00:00 | AMD EPYC 9V45 96-Core Processor | [2.12, 0.6, 0.2] / [1.12, 1.13, 0.98] |
| b-gate-baseline-linux-x86_64-cp313-timing-51964981184-1.json | frozen | linux-x86_64 | cp313 | 2026-12-26T15:02:23+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [3.1, 1.11, 0.41] / [1.13, 1.14, 0.59] |
| b-gate-baseline-linux-x86_64-cp313-child-small-51964981184-1.json | frozen | linux-x86_64 | cp313 | 2026-12-26T15:02:24+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [2.34, 0.67, 0.23] / [1.65, 2.37, 3.2] |
| b-gate-baseline-linux-x86_64-cp313-memory-51964981184-1.json | frozen | linux-x86_64 | cp313 | 2026-12-26T15:02:25+00:00 | AMD EPYC 7763 64-Core Processor | [2.66, 0.91, 0.33] / [1.13, 1.14, 1.05] |
| b-gate-baseline-macos-arm64-cp313.json | frozen | macos-arm64 | cp313 | 2026-12-26T19:15:41+00:00 | Apple M2 Pro | [1.47, 2.3, 2.71] / [4.23, 3.97, 5.43] |
| b-gate-baseline-macos-arm64-cp314.json | frozen | macos-arm64 | cp314 | 2026-12-26T20:31:50+00:00 | Apple M2 Pro | [1.68, 2.05, 3.33] / [2.32, 2.71, 4.48] |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | compare | linux-x86_64 | cp314 | 2026-12-09T19:00:47+00:00 | AMD EPYC 9V45 96-Core Processor | [1.13, 0.8, 0.36] / [1.13, 1.05, 0.65] |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | compare | linux-x86_64 | cp313 | 2026-12-09T19:01:07+00:00 | AMD EPYC 9V45 96-Core Processor | [1.17, 0.86, 0.39] / [1.15, 1.08, 0.67] |
| b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json | compare | linux-x86_64 | cp314 | 2026-12-09T19:18:03+00:00 | AMD EPYC 9V45 96-Core Processor | [1.07, 1.12, 0.91] / [1.1, 1.12, 1.09] |
| b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json | compare | linux-x86_64 | cp313 | 2026-12-09T19:24:30+00:00 | AMD EPYC 9V45 96-Core Processor | [1.07, 1.12, 1.0] / [1.11, 1.11, 1.09] |
| b-gate-2026-12-09-linux-x86_64-cp314-child-48379919772-1.json | compare | linux-x86_64 | cp314 | 2026-12-09T19:45:01+00:00 | AMD EPYC 9V45 96-Core Processor | [1.25, 1.3, 1.58] / [1.06, 1.2, 1.58] |
| b-gate-2026-12-09-linux-x86_64-cp313-child-48379919772-1.json | compare | linux-x86_64 | cp313 | 2026-12-09T20:17:02+00:00 | AMD EPYC 9V74 80-Core Processor | [1.01, 1.12, 1.4] / [1.08, 1.16, 1.42] |
| b-gate-2026-12-09-linux-x86_64-cp313-child-small-48379919772-1.json | compare | linux-x86_64 | cp313 | 2026-12-09T20:23:47+00:00 | Intel(R) Xeon(R) 6973P-C | [1.7, 2.5, 3.36] / [2.72, 2.7, 3.35] |
| b-gate-2026-12-09-linux-x86_64-cp314-child-small-48379919772-1.json | compare | linux-x86_64 | cp314 | 2026-12-09T20:29:17+00:00 | AMD EPYC 9V74 80-Core Processor | [1.95, 2.45, 3.27] / [2.56, 2.64, 3.27] |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | compare | linux-x86_64 | cp311 | 2026-12-09T20:50:11+00:00 | Intel(R) Xeon(R) 6973P-C | [1.65, 0.52, 0.23] / [1.11, 1.13, 1.07] |
| b-gate-2026-12-09-linux-x86_64-cp315-child-small-48401993457-1.json | compare | linux-x86_64 | cp315 | 2026-12-09T20:50:14+00:00 | AMD EPYC 9V74 80-Core Processor | [2.15, 0.58, 0.2] / [2.57, 2.66, 3.22] |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | compare | linux-x86_64 | cp315 | 2026-12-09T20:50:23+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | [2.08, 0.61, 0.21] / [1.23, 1.15, 1.09] |
| b-gate-2026-12-09-linux-x86_64-cp314t-child-48401993457-1.json | compare | linux-x86_64 | cp314t | 2026-12-09T20:50:24+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [1.72, 0.51, 0.18] / [1.09, 1.23, 1.53] |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | compare | linux-x86_64 | cp311 | 2026-12-09T20:50:30+00:00 | Intel(R) Xeon(R) 6975P-C | [1.36, 0.59, 0.23] / [1.02, 0.92, 0.52] |
| b-gate-2026-12-09-linux-x86_64-cp311-child-48401993457-1.json | compare | linux-x86_64 | cp311 | 2026-12-09T20:50:32+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [1.91, 0.69, 0.25] / [1.27, 1.18, 1.36] |
| b-gate-2026-12-09-linux-x86_64-cp314t-child-small-48401993457-1.json | compare | linux-x86_64 | cp314t | 2026-12-09T20:50:37+00:00 | AMD EPYC 7763 64-Core Processor | [2.0, 0.68, 0.28] / [2.53, 2.81, 3.36] |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | compare | linux-x86_64 | cp314t | 2026-12-09T20:51:34+00:00 | AMD EPYC 9V74 80-Core Processor | [1.79, 0.44, 0.15] / [1.19, 1.16, 1.07] |
| b-gate-2026-12-09-linux-x86_64-cp311-child-small-48401993457-1.json | compare | linux-x86_64 | cp311 | 2026-12-09T20:54:09+00:00 | AMD EPYC 9V45 96-Core Processor | [1.63, 0.42, 0.14] / [2.72, 2.61, 3.07] |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | compare | linux-x86_64 | cp314t | 2026-12-09T20:54:10+00:00 | AMD EPYC 9V45 96-Core Processor | [1.35, 0.42, 0.15] / [1.08, 0.96, 0.53] |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | compare | linux-x86_64 | cp315 | 2026-12-09T20:54:17+00:00 | AMD EPYC 9V74 80-Core Processor | [2.74, 0.88, 0.31] / [1.09, 1.09, 0.64] |
| b-gate-2026-12-09-linux-x86_64-cp315-child-48401993457-1.json | compare | linux-x86_64 | cp315 | 2026-12-09T20:57:17+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [2.35, 0.71, 0.25] / [1.11, 1.14, 1.38] |
| b-gate-2026-12-10-macos-arm64-cp313.json | compare | macos-arm64 | cp313 | 2026-12-09T22:09:00+00:00 | Apple M2 Pro | [1.85, 2.57, 3.69] / [9.91, 9.03, 9.94] |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | compare | linux-x86_64 | cp313 | 2026-12-14T01:11:15+00:00 | AMD EPYC 9V45 96-Core Processor | [0.97, 0.75, 0.34] / [1.25, 1.07, 0.64] |
| b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | compare | linux-x86_64 | cp313 | 2026-12-14T01:36:04+00:00 | AMD EPYC 7763 64-Core Processor | [1.2, 1.2, 1.07] / [1.08, 1.11, 1.12] |
| b-gate-2026-12-14-macos-arm64-cp313.json | compare | macos-arm64 | cp313 | 2026-12-14T01:53:34+00:00 | Apple M2 Pro | [1.3, 6.13, 7.67] / [2.16, 2.49, 3.17] |
| b-gate-2026-12-14-linux-x86_64-cp313-child-small-49189442383-1.json | compare | linux-x86_64 | cp313 | 2026-12-14T02:28:26+00:00 | Intel(R) Xeon(R) 6975P-C | [1.87, 2.43, 3.22] / [2.46, 2.54, 3.24] |
| b-gate-2026-12-14-linux-x86_64-cp313-child-49189442383-1.json | compare | linux-x86_64 | cp313 | 2026-12-14T02:32:30+00:00 | AMD EPYC 7763 64-Core Processor | [1.34, 1.26, 1.46] / [1.13, 1.17, 1.4] |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | compare | linux-x86_64 | cp314 | 2026-12-25T23:40:19+00:00 | AMD EPYC 9V45 96-Core Processor | [1.16, 0.85, 0.38] / [1.05, 1.03, 0.64] |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | compare | linux-x86_64 | cp313 | 2026-12-25T23:42:01+00:00 | Intel(R) Xeon(R) 6975P-C | [1.0, 0.87, 0.48] / [1.0, 0.98, 0.69] |
| b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | compare | linux-x86_64 | cp314 | 2026-12-25T23:58:49+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | [1.21, 1.19, 1.02] / [1.06, 1.11, 1.09] |
| b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T00:00:41+00:00 | Intel(R) Xeon(R) 6973P-C | [1.06, 1.12, 0.96] / [1.09, 1.11, 1.09] |
| b-gate-2026-12-25-linux-x86_64-cp314-child-51865130131-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T00:30:43+00:00 | AMD EPYC 9V45 96-Core Processor | [1.22, 1.27, 1.55] / [1.11, 1.19, 1.55] |
| b-gate-2026-12-25-linux-x86_64-cp313-child-51865130131-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T00:51:28+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | [1.18, 1.19, 1.45] / [1.2, 1.18, 1.41] |
| b-gate-2026-12-25-linux-x86_64-cp314-child-small-51865130131-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T00:59:58+00:00 | AMD EPYC 9V74 80-Core Processor | [1.57, 2.44, 3.36] / [2.82, 2.74, 3.39] |
| b-gate-2026-12-25-linux-x86_64-cp313-child-small-51865130131-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T01:27:03+00:00 | AMD EPYC 9V74 80-Core Processor | [1.66, 2.38, 3.17] / [2.48, 2.57, 3.12] |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T15:05:58+00:00 | AMD EPYC 9V74 80-Core Processor | [1.23, 0.99, 0.49] / [1.2, 1.12, 0.73] |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T15:06:09+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [1.13, 1.14, 0.59] / [1.14, 1.12, 0.79] |
| b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T15:25:11+00:00 | AMD EPYC 9V45 96-Core Processor | [1.11, 1.13, 0.98] / [1.04, 1.09, 1.08] |
| b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T15:30:47+00:00 | AMD EPYC 7763 64-Core Processor | [1.13, 1.14, 1.05] / [1.11, 1.12, 1.14] |
| b-gate-2026-12-26-linux-x86_64-cp314-child-51964981184-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T15:48:52+00:00 | AMD EPYC 9V45 96-Core Processor | [1.06, 1.25, 1.56] / [1.15, 1.23, 1.57] |
| b-gate-2026-12-26-linux-x86_64-cp313-child-51964981184-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T16:02:42+00:00 | AMD EPYC 9V45 96-Core Processor | [1.07, 1.19, 1.5] / [1.23, 1.22, 1.52] |
| b-gate-2026-12-26-linux-x86_64-cp314-child-small-51964981184-1.json | compare | linux-x86_64 | cp314 | 2026-12-26T16:28:47+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [1.73, 2.5, 3.36] / [2.61, 2.7, 3.36] |
| b-gate-2026-12-26-linux-x86_64-cp313-child-small-51964981184-1.json | compare | linux-x86_64 | cp313 | 2026-12-26T16:46:53+00:00 | INTEL(R) XEON(R) PLATINUM 8573C | [1.65, 2.37, 3.2] / [2.73, 2.73, 3.25] |
| b-gate-2026-12-26-macos-arm64-cp313.json | compare | macos-arm64 | cp313 | 2026-12-26T20:24:32+00:00 | Apple M2 Pro | [2.44, 2.83, 4.3] / [2.84, 2.89, 4.26] |
| b-gate-2026-12-26-macos-arm64-cp314.json | compare | macos-arm64 | cp314 | 2026-12-26T21:36:00+00:00 | Apple M2 Pro | [1.81, 2.38, 4.14] / [2.13, 2.25, 3.08] |
| b-gate-2026-12-27-macos-arm64-cp311.json | compare | macos-arm64 | cp311 | 2026-12-26T23:09:38+00:00 | Apple M2 Pro | [1.27, 2.46, 2.8] / [1.89, 1.97, 2.69] |
| b-gate-2026-12-27-macos-arm64-cp314t.json | compare | macos-arm64 | cp314t | 2026-12-27T00:47:19+00:00 | Apple M2 Pro | [1.35, 1.8, 2.57] / [1.7, 2.04, 2.84] |
| b-gate-2026-12-27-macos-arm64-cp315.json | compare | macos-arm64 | cp315 | 2026-12-27T01:58:24+00:00 | Apple M2 Pro | [1.65, 1.95, 2.75] / [3.38, 3.03, 3.48] |
| b-gate-2026-12-27-linux-arm64-cp313.json | compare | linux-arm64 | cp313 | 2026-12-27T03:48:05+00:00 | None | [1.06, 1.03, 1.0] / [2.22, 2.01, 2.01] |
| b-gate-2026-12-27-linux-arm64-cp314.json | compare | linux-arm64 | cp314 | 2026-12-27T06:46:21+00:00 | None | [0.85, 1.08, 1.57] / [1.74, 1.41, 1.33] |
| b-gate-2026-12-09-linux-x86_64-cp311-semantic-48379919772-1.json | semantic | linux-x86_64 | cp311 | 2026-12-09T18:57:50+00:00 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz |  /  |
| b-gate-2026-12-09-linux-x86_64-cp314t-semantic-48379919772-1.json | semantic | linux-x86_64 | cp314t | 2026-12-09T18:58:04+00:00 | AMD EPYC 9V45 96-Core Processor |  /  |
| b-gate-2026-12-14-linux-x86_64-cp311-semantic-49189442383-1.json | semantic | linux-x86_64 | cp311 | 2026-12-14T01:07:44+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-14-linux-x86_64-cp314t-semantic-49189442383-1.json | semantic | linux-x86_64 | cp314t | 2026-12-14T01:07:49+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-25-linux-x86_64-cp311-semantic-51865130131-1.json | semantic | linux-x86_64 | cp311 | 2026-12-25T23:37:03+00:00 | AMD EPYC 9V45 96-Core Processor |  /  |
| b-gate-2026-12-25-linux-x86_64-cp314t-semantic-51865130131-1.json | semantic | linux-x86_64 | cp314t | 2026-12-25T23:37:23+00:00 | AMD EPYC 9V45 96-Core Processor |  /  |
| b-gate-2026-12-26-linux-x86_64-cp311-semantic-51964981184-1.json | semantic | linux-x86_64 | cp311 | 2026-12-26T15:02:27+00:00 | Intel(R) Xeon(R) 6975P-C |  /  |
| b-gate-2026-12-26-linux-x86_64-cp314t-semantic-51964981184-1.json | semantic | linux-x86_64 | cp314t | 2026-12-26T15:02:32+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-27-macos-arm64-cp311-semantic.json | semantic | macos-arm64 | cp311 | 2026-12-26T22:58:46+00:00 | Apple M2 Pro |  /  |
| b-gate-2026-12-27-macos-arm64-cp314t-semantic.json | semantic | macos-arm64 | cp314t | 2026-12-26T22:58:54+00:00 | Apple M2 Pro |  /  |
| b-gate-2026-12-09-linux-x86_64-cp313-cost-48379919772-1.json | cost | linux-x86_64 | cp313 | 2026-12-09T19:00:17+00:00 | INTEL(R) XEON(R) PLATINUM 8573C |  /  |
| b-gate-2026-12-14-linux-x86_64-cp313-cost-49189442383-1.json | cost | linux-x86_64 | cp313 | 2026-12-14T01:10:05+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-25-linux-x86_64-cp313-cost-51865130131-1.json | cost | linux-x86_64 | cp313 | 2026-12-25T23:38:43+00:00 | AMD EPYC 9V45 96-Core Processor |  /  |
| b-gate-2026-12-26-linux-x86_64-cp313-cost-51964981184-1.json | cost | linux-x86_64 | cp313 | 2026-12-26T15:04:53+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-27-macos-arm64-cp313-cost.json | cost | macos-arm64 | cp313 | 2026-12-26T23:06:52+00:00 | Apple M2 Pro |  /  |
| b-gate-2026-12-27-macos-arm64-cp313-cost-2.json | cost | macos-arm64 | cp313 | 2026-12-27T09:42:42+00:00 | Apple M2 Pro |  /  |

### Informational

| file | platform | interp. | case | unit | 3.x median | native median | head / base | 95% CI of head / base |
|---|---|---|---|---|---|---|---|---|
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `parse.response.getUpdates.100` | us | 4,331.456 | 696.417 | 0.1608 | 0.1431..0.1616 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `parse.update.media.large` | us | 212.025 | 35.349 | 0.1667 | 0.1649..0.1707 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `parse.update.callback` | us | 21.158 | 3.591 | 0.1697 | 0.1584..0.1741 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `access.filter.magic` | us | 0.608 | 0.264 | 0.4339 | 0.4298..0.4413 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `serialise.to_json` | us | 36.720 | 19.790 | 0.5389 | 0.5359..0.5431 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `serialise.to_dict` | us | 35.427 | 27.417 | 0.7739 | 0.7704..0.7792 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `serialise.pickle` | us | 109.182 | 12.849 | 0.1177 | 0.1172..0.1185 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `shortcut.answer` | us | 5.817 | 0.628 | 0.1080 | 0.1022..0.1115 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `subclass.instantiate` | us | 56.118 | 9.824 | 0.1751 | 0.1682..0.1808 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 420.149 | 431.504 | 1.0270 | 1.0185..1.0439 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 353.713 | 366.380 | 1.0358 | 1.0266..1.0478 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 31.327 | 29.348 | 0.9368 | 0.9285..0.9487 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 23.152 | 21.088 | 0.9109 | 0.9013..0.9619 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 120.835 | 126.172 | 1.0442 | 1.0303..1.0557 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 105.475 | 109.679 | 1.0399 | 0.9975..1.0479 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 195.048 | 205.319 | 1.0527 | 1.0490..1.0688 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 173.360 | 181.175 | 1.0451 | 1.0388..1.0515 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 185.555 | 196.289 | 1.0578 | 1.0509..1.0658 |
| b-gate-2026-12-09-linux-x86_64-cp314-timing-48379919772-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 161.857 | 172.153 | 1.0636 | 1.0375..1.0713 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `parse.response.getUpdates.100` | us | 4,202.055 | 678.425 | 0.1615 | 0.1309..0.1628 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `parse.update.media.large` | us | 205.120 | 34.897 | 0.1701 | 0.1688..0.1720 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `parse.update.callback` | us | 20.482 | 3.556 | 0.1736 | 0.1704..0.1765 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `access.filter.magic` | us | 0.573 | 0.297 | 0.5188 | 0.5033..0.5248 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `serialise.to_json` | us | 36.486 | 18.143 | 0.4972 | 0.4949..0.5063 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `serialise.to_dict` | us | 36.129 | 24.858 | 0.6880 | 0.6773..0.7059 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `serialise.pickle` | us | 94.611 | 12.089 | 0.1278 | 0.1253..0.1317 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `shortcut.answer` | us | 5.642 | 0.650 | 0.1153 | 0.1108..0.1186 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `subclass.instantiate` | us | 54.010 | 9.589 | 0.1775 | 0.1745..0.1792 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 378.955 | 397.289 | 1.0484 | 1.0320..1.0863 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 320.086 | 342.165 | 1.0690 | 1.0504..1.0763 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 24.882 | 25.814 | 1.0374 | 0.9924..1.0733 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 19.464 | 19.905 | 1.0227 | 1.0154..1.0433 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 112.331 | 121.977 | 1.0859 | 1.0515..1.1203 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 96.999 | 104.592 | 1.0783 | 1.0708..1.1064 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 186.969 | 203.059 | 1.0861 | 1.0712..1.1058 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 163.190 | 176.910 | 1.0841 | 1.0784..1.0942 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 177.571 | 193.108 | 1.0875 | 1.0641..1.1074 |
| b-gate-2026-12-09-linux-x86_64-cp313-timing-48379919772-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 158.755 | 171.050 | 1.0775 | 1.0627..1.0919 |
| b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json | linux-x86_64 | cp314 | `memory.retained.materialised` | B | 42,049 | 14,213 | 0.3380 | 0.3380..0.3384 |
| b-gate-2026-12-09-linux-x86_64-cp314-memory-48379919772-1.json | linux-x86_64 | cp314 | `memory.retained.raw` | B | 62,482 | 16,100 | 0.2577 | 0.2577..0.2577 |
| b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json | linux-x86_64 | cp313 | `memory.retained.materialised` | B | 41,583 | 14,167 | 0.3407 | 0.3407..0.3410 |
| b-gate-2026-12-09-linux-x86_64-cp313-memory-48379919772-1.json | linux-x86_64 | cp313 | `memory.retained.raw` | B | 62,018 | 16,102 | 0.2596 | 0.2596..0.2596 |
| b-gate-2026-12-09-linux-x86_64-cp313-child-small-48379919772-1.json | linux-x86_64 | cp313 | `memory.retained.child.chat` | B | 2,906 | 1,877 | 0.6459 | 0.6239..0.6580 |
| b-gate-2026-12-09-linux-x86_64-cp313-child-small-48379919772-1.json | linux-x86_64 | cp313 | `memory.retained.child.user` | B | 1,616 | 1,877 | 1.1619 | 1.1613..1.1639 |
| b-gate-2026-12-09-linux-x86_64-cp314-child-small-48379919772-1.json | linux-x86_64 | cp314 | `memory.retained.child.chat` | B | 2,953 | 1,878 | 0.6357 | 0.6278..0.6543 |
| b-gate-2026-12-09-linux-x86_64-cp314-child-small-48379919772-1.json | linux-x86_64 | cp314 | `memory.retained.child.user` | B | 1,630 | 1,874 | 1.1503 | 1.1480..1.1544 |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.untouched` | B | 41,600 | 8,268 | 0.1987 | 0.1987..0.1988 |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.typical-access` | B | 41,598 | 9,503 | 0.2285 | 0.2284..0.2285 |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.materialised` | B | 41,598 | 14,405 | 0.3463 | 0.3462..0.3466 |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.raw` | B | 62,033 | 16,147 | 0.2603 | 0.2603..0.2603 |
| b-gate-2026-12-09-linux-x86_64-cp311-memory-48401993457-1.json | linux-x86_64 | cp311 | `memory.sustained-gc` | us | 87.898 | 13.152 | 0.1496 | 0.1495..0.1498 |
| b-gate-2026-12-09-linux-x86_64-cp315-child-small-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.child.chat` | B | 2,984 | 1,881 | 0.6303 | 0.6180..0.6505 |
| b-gate-2026-12-09-linux-x86_64-cp315-child-small-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.child.user` | B | 1,647 | 1,881 | 1.1421 | 1.1401..1.1447 |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.untouched` | B | 41,890 | 8,237 | 0.1966 | 0.1966..0.1967 |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.typical-access` | B | 41,895 | 9,474 | 0.2261 | 0.2261..0.2262 |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.materialised` | B | 41,894 | 14,214 | 0.3393 | 0.3392..0.3397 |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.raw` | B | 62,337 | 15,939 | 0.2557 | 0.2557..0.2558 |
| b-gate-2026-12-09-linux-x86_64-cp315-memory-48401993457-1.json | linux-x86_64 | cp315 | `memory.sustained-gc` | us | 90.233 | 13.939 | 0.1545 | 0.1544..0.1545 |
| b-gate-2026-12-09-linux-x86_64-cp314t-child-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.child` | B | 43,461 | 8,689 | 0.1999 | 0.1999..0.2001 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.update.realistic` | us | 81.554 | 12.089 | 0.1482 | 0.1477..0.1494 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.update.text.small` | us | 16.085 | 2.247 | 0.1397 | 0.1394..0.1401 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.response.getUpdates.100.spike` | us | 5,935.950 | 849.836 | 0.1432 | 0.1425..0.1438 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.response.sendMessage` | us | 15.822 | 1.686 | 0.1065 | 0.1059..0.1070 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.response.getUpdates.100` | us | 6,072.867 | 815.914 | 0.1344 | 0.1340..0.1348 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.update.media.large` | us | 298.810 | 41.206 | 0.1379 | 0.1368..0.1387 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `parse.update.callback` | us | 30.664 | 4.454 | 0.1453 | 0.1444..0.1455 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `access.first.update.realistic` | us | 2.961 | 1.451 | 0.4899 | 0.4783..0.5090 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `access.first.update.text.small` | us | 1.019 | 0.822 | 0.8066 | 0.8000..0.8109 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `access.warm.update.realistic` | us | 2.923 | 0.988 | 0.3380 | 0.3290..0.3492 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `access.warm.update.text.small` | us | 1.039 | 0.603 | 0.5803 | 0.5732..0.5897 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `access.filter.magic` | us | 0.772 | 0.443 | 0.5744 | 0.5706..0.5767 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `encode.request.sendMessage.plain` | us | 12.621 | 0.502 | 0.0398 | 0.0396..0.0399 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `encode.request.sendMessage.defaults` | us | 22.773 | 0.610 | 0.0268 | 0.0267..0.0272 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `serialise.to_json` | us | 41.374 | 20.674 | 0.4997 | 0.4981..0.5011 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `serialise.to_dict` | us | 42.196 | 28.253 | 0.6696 | 0.6677..0.6735 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `serialise.pickle` | us | 136.590 | 15.741 | 0.1152 | 0.1148..0.1157 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `shortcut.answer` | us | 9.666 | 0.710 | 0.0734 | 0.0728..0.0741 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `subclass.instantiate` | us | 80.614 | 11.494 | 0.1426 | 0.1422..0.1434 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 50.641 | 50.029 | 0.9879 | 0.9816..0.9948 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 37.932 | 37.382 | 0.9855 | 0.9770..0.9917 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 189.180 | 198.429 | 1.0489 | 1.0434..1.0562 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 160.617 | 175.584 | 1.0932 | 1.0912..1.0982 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 297.934 | 322.525 | 1.0825 | 1.0761..1.0910 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 265.304 | 288.823 | 1.0886 | 1.0740..1.0949 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 289.668 | 311.631 | 1.0758 | 1.0678..1.0850 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 251.654 | 283.098 | 1.1249 | 1.1163..1.1356 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 623.135 | 676.155 | 1.0851 | 1.0799..1.0901 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 530.998 | 575.701 | 1.0842 | 1.0765..1.0907 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 49.582 | 50.001 | 1.0084 | 1.0012..1.0133 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 37.439 | 38.168 | 1.0195 | 1.0119..1.0230 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 188.431 | 199.873 | 1.0607 | 1.0489..1.0679 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 158.670 | 173.662 | 1.0945 | 1.0862..1.1025 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 299.353 | 322.408 | 1.0770 | 1.0702..1.0781 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 260.813 | 287.202 | 1.1012 | 1.0941..1.1122 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 284.685 | 311.481 | 1.0941 | 1.0920..1.0983 |
| b-gate-2026-12-09-linux-x86_64-cp311-timing-48401993457-1.json | linux-x86_64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 249.736 | 281.019 | 1.1253 | 1.1211..1.1318 |
| b-gate-2026-12-09-linux-x86_64-cp311-child-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.child` | B | 41,166 | 8,689 | 0.2111 | 0.2106..0.2115 |
| b-gate-2026-12-09-linux-x86_64-cp314t-child-small-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.child.chat` | B | 3,059 | 1,882 | 0.6151 | 0.6122..0.6173 |
| b-gate-2026-12-09-linux-x86_64-cp314t-child-small-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.child.user` | B | 1,756 | 1,879 | 1.0700 | 1.0645..1.0727 |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.untouched` | B | 45,068 | 8,365 | 0.1856 | 0.1856..0.1857 |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.typical-access` | B | 45,065 | 9,649 | 0.2141 | 0.2140..0.2142 |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.materialised` | B | 45,067 | 14,958 | 0.3319 | 0.3318..0.3326 |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | linux-x86_64 | cp314t | `memory.retained.raw` | B | 66,241 | 16,880 | 0.2548 | 0.2547..0.2549 |
| b-gate-2026-12-09-linux-x86_64-cp314t-memory-48401993457-1.json | linux-x86_64 | cp314t | `memory.sustained-gc` | us | 86.951 | 12.375 | 0.1423 | 0.1420..0.1427 |
| b-gate-2026-12-09-linux-x86_64-cp311-child-small-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.child.chat` | B | 2,979 | 1,876 | 0.6296 | 0.6157..0.6343 |
| b-gate-2026-12-09-linux-x86_64-cp311-child-small-48401993457-1.json | linux-x86_64 | cp311 | `memory.retained.child.user` | B | 1,618 | 1,878 | 1.1608 | 1.1579..1.1617 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.update.realistic` | us | 60.561 | 9.737 | 0.1608 | 0.1585..0.1668 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.update.text.small` | us | 12.969 | 1.923 | 0.1483 | 0.1445..0.1521 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.response.getUpdates.100.spike` | us | 4,598.919 | 692.995 | 0.1507 | 0.1468..0.1559 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.response.sendMessage` | us | 12.152 | 1.474 | 0.1213 | 0.1172..0.1229 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.response.getUpdates.100` | us | 4,643.002 | 677.224 | 0.1459 | 0.1406..0.1485 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.update.media.large` | us | 218.449 | 32.244 | 0.1476 | 0.1467..0.1491 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `parse.update.callback` | us | 22.676 | 3.573 | 0.1576 | 0.1554..0.1587 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `access.first.update.realistic` | us | 1.978 | 1.214 | 0.6135 | 0.5909..0.6184 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `access.first.update.text.small` | us | 0.727 | 0.726 | 0.9992 | 0.9881..1.0175 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `access.warm.update.realistic` | us | 1.985 | 0.801 | 0.4037 | 0.3954..0.4109 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `access.warm.update.text.small` | us | 0.765 | 0.599 | 0.7830 | 0.7366..0.8142 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `access.filter.magic` | us | 0.722 | 0.297 | 0.4117 | 0.4110..0.4134 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `encode.request.sendMessage.plain` | us | 8.980 | 0.509 | 0.0566 | 0.0559..0.0573 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `encode.request.sendMessage.defaults` | us | 16.158 | 0.581 | 0.0360 | 0.0348..0.0366 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `serialise.to_json` | us | 48.003 | 18.757 | 0.3907 | 0.3782..0.3999 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `serialise.to_dict` | us | 49.497 | 26.523 | 0.5359 | 0.5047..0.5443 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `serialise.pickle` | us | 100.443 | 11.901 | 0.1185 | 0.1148..0.1213 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `shortcut.answer` | us | 6.596 | 0.720 | 0.1092 | 0.1069..0.1097 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `subclass.instantiate` | us | 59.692 | 9.208 | 0.1543 | 0.1500..0.1563 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 28.883 | 28.945 | 1.0021 | 0.9930..1.0119 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 23.144 | 23.024 | 0.9948 | 0.9581..1.0114 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 129.616 | 133.688 | 1.0314 | 1.0031..1.0727 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 113.785 | 117.402 | 1.0318 | 0.9996..1.0608 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 212.161 | 228.630 | 1.0776 | 1.0544..1.0923 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 191.982 | 202.955 | 1.0572 | 1.0225..1.0818 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 208.910 | 220.655 | 1.0562 | 1.0215..1.1080 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 183.726 | 192.915 | 1.0500 | 1.0274..1.0789 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 448.934 | 463.937 | 1.0334 | 1.0036..1.0494 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 378.640 | 385.578 | 1.0183 | 0.9916..1.0372 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 30.569 | 30.781 | 1.0070 | 0.9605..1.0456 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 23.667 | 23.390 | 0.9883 | 0.9836..1.0179 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 131.099 | 137.710 | 1.0504 | 1.0259..1.0612 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 113.880 | 120.170 | 1.0552 | 1.0159..1.0872 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 225.264 | 239.332 | 1.0624 | 1.0497..1.0886 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 194.895 | 205.969 | 1.0568 | 1.0459..1.1059 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 208.931 | 222.056 | 1.0628 | 1.0354..1.1105 |
| b-gate-2026-12-09-linux-x86_64-cp314t-timing-48401993457-1.json | linux-x86_64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 187.393 | 194.690 | 1.0389 | 1.0065..1.0975 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.update.realistic` | us | 78.515 | 12.202 | 0.1554 | 0.1537..0.1568 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.update.text.small` | us | 15.543 | 2.386 | 0.1535 | 0.1531..0.1540 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.response.getUpdates.100.spike` | us | 5,827.133 | 873.445 | 0.1499 | 0.1482..0.1509 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.response.sendMessage` | us | 14.483 | 1.817 | 0.1254 | 0.1243..0.1263 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.response.getUpdates.100` | us | 5,900.288 | 839.712 | 0.1423 | 0.1415..0.1429 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.update.media.large` | us | 295.258 | 44.958 | 0.1523 | 0.1509..0.1528 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `parse.update.callback` | us | 28.972 | 4.514 | 0.1558 | 0.1552..0.1559 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `access.first.update.realistic` | us | 2.896 | 1.646 | 0.5685 | 0.5576..0.5761 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `access.first.update.text.small` | us | 1.001 | 0.931 | 0.9295 | 0.9218..0.9432 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `access.warm.update.realistic` | us | 2.904 | 1.059 | 0.3646 | 0.3599..0.3714 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `access.warm.update.text.small` | us | 0.971 | 0.737 | 0.7588 | 0.7380..0.7705 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `access.filter.magic` | us | 0.849 | 0.373 | 0.4391 | 0.4372..0.4415 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `encode.request.sendMessage.plain` | us | 9.648 | 0.624 | 0.0647 | 0.0636..0.0654 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `encode.request.sendMessage.defaults` | us | 17.802 | 0.681 | 0.0382 | 0.0377..0.0391 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `serialise.to_json` | us | 54.323 | 20.044 | 0.3690 | 0.3680..0.3695 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `serialise.to_dict` | us | 52.832 | 29.647 | 0.5612 | 0.5583..0.5626 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `serialise.pickle` | us | 140.719 | 14.756 | 0.1049 | 0.1043..0.1054 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `shortcut.answer` | us | 7.772 | 0.850 | 0.1094 | 0.1086..0.1126 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `subclass.instantiate` | us | 76.824 | 11.688 | 0.1521 | 0.1519..0.1535 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 34.204 | 33.821 | 0.9888 | 0.9846..0.9930 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 26.805 | 26.043 | 0.9716 | 0.9674..0.9936 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 149.596 | 156.512 | 1.0462 | 1.0421..1.0622 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 129.275 | 135.276 | 1.0464 | 1.0434..1.0517 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 245.679 | 261.305 | 1.0636 | 1.0607..1.0722 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 214.788 | 228.918 | 1.0658 | 1.0611..1.0718 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 240.433 | 254.896 | 1.0602 | 1.0574..1.0670 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 208.877 | 222.635 | 1.0659 | 1.0572..1.0701 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 499.992 | 520.615 | 1.0412 | 1.0378..1.0475 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 424.568 | 439.574 | 1.0353 | 1.0230..1.0367 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 34.367 | 33.464 | 0.9737 | 0.9688..0.9808 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 26.723 | 26.145 | 0.9784 | 0.9646..0.9876 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 149.475 | 158.191 | 1.0583 | 1.0512..1.0626 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 129.446 | 135.515 | 1.0469 | 1.0452..1.0522 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 245.573 | 262.289 | 1.0681 | 1.0659..1.0702 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 215.876 | 229.539 | 1.0633 | 1.0441..1.0704 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 239.720 | 255.346 | 1.0652 | 1.0517..1.0692 |
| b-gate-2026-12-09-linux-x86_64-cp315-timing-48401993457-1.json | linux-x86_64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 208.513 | 223.393 | 1.0714 | 1.0699..1.0754 |
| b-gate-2026-12-09-linux-x86_64-cp315-child-48401993457-1.json | linux-x86_64 | cp315 | `memory.retained.child` | B | 41,425 | 8,694 | 0.2099 | 0.2091..0.2100 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.response.getUpdates.100` | us | 5,647.848 | 739.969 | 0.1310 | 0.1304..0.1329 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.media.large` | us | 273.785 | 39.043 | 0.1426 | 0.1423..0.1434 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.callback` | us | 31.426 | 4.298 | 0.1368 | 0.1359..0.1374 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `access.filter.magic` | us | 0.832 | 0.456 | 0.5481 | 0.5459..0.5527 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.chat` | B | 2,840 | 1,267 | 0.4463 | 0.4454..0.4476 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.user` | B | 1,605 | 1,263 | 0.7868 | 0.7847..0.7899 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.materialised` | B | 43,375 | 14,061 | 0.3242 | 0.3241..0.3243 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.raw` | B | 64,549 | 16,211 | 0.2511 | 0.2510..0.2512 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 976.454 | 916.049 | 0.9381 | 0.5443..1.7965 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 470.748 | 499.726 | 1.0616 | 0.8037..1.2498 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 60.526 | 62.061 | 1.0253 | 0.7429..1.5181 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 28.681 | 28.992 | 1.0108 | 0.8657..1.1313 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 214.905 | 230.542 | 1.0728 | 0.9079..1.2351 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 131.448 | 129.891 | 0.9882 | 0.8671..1.2212 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 353.249 | 377.133 | 1.0676 | 0.7885..1.2893 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 219.895 | 239.172 | 1.0877 | 0.9213..1.2367 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 297.467 | 312.089 | 1.0492 | 0.8290..1.3025 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 213.222 | 226.514 | 1.0623 | 0.8416..1.7913 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_json` | us | 61.519 | 28.332 | 0.4606 | 0.4161..0.4977 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_dict` | us | 55.618 | 40.208 | 0.7229 | 0.2909..1.7838 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.pickle` | us | 141.860 | 13.538 | 0.0954 | 0.0741..0.1289 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `shortcut.answer` | us | 7.697 | 1.035 | 0.1345 | 0.1236..0.1398 |
| b-gate-2026-12-10-macos-arm64-cp313.json | macos-arm64 | cp313 | `subclass.instantiate` | us | 163.602 | 23.726 | 0.1450 | 0.1108..0.1622 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `parse.response.getUpdates.100` | us | 4,023.739 | 648.261 | 0.1611 | 0.1596..0.1623 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `parse.update.media.large` | us | 198.172 | 33.261 | 0.1678 | 0.1653..0.1697 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `parse.update.callback` | us | 19.878 | 3.372 | 0.1696 | 0.1682..0.1723 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `access.filter.magic` | us | 0.555 | 0.281 | 0.5070 | 0.5030..0.5111 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `serialise.to_json` | us | 35.496 | 17.895 | 0.5041 | 0.4960..0.5122 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `serialise.to_dict` | us | 35.545 | 25.044 | 0.7046 | 0.6901..0.7076 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `serialise.pickle` | us | 97.183 | 12.129 | 0.1248 | 0.1237..0.1267 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `shortcut.answer` | us | 5.384 | 0.635 | 0.1180 | 0.1156..0.1196 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `subclass.instantiate` | us | 52.639 | 9.331 | 0.1773 | 0.1764..0.1790 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 369.262 | 391.278 | 1.0596 | 1.0209..1.1082 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 312.130 | 331.523 | 1.0621 | 1.0370..1.0747 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 25.144 | 25.018 | 0.9950 | 0.9746..1.0091 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 19.721 | 19.815 | 1.0047 | 0.9759..1.0120 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 109.162 | 119.251 | 1.0924 | 1.0688..1.0972 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 95.235 | 102.547 | 1.0768 | 1.0382..1.0791 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 178.278 | 193.189 | 1.0836 | 1.0624..1.1089 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 158.983 | 167.468 | 1.0534 | 1.0388..1.1111 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 174.853 | 187.492 | 1.0723 | 1.0270..1.0876 |
| b-gate-2026-12-14-linux-x86_64-cp313-timing-49189442383-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 153.957 | 169.935 | 1.1038 | 1.0738..1.1472 |
| b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | linux-x86_64 | cp313 | `memory.retained.materialised` | B | 41,584 | 14,181 | 0.3410 | 0.3405..0.3410 |
| b-gate-2026-12-14-linux-x86_64-cp313-memory-49189442383-1.json | linux-x86_64 | cp313 | `memory.retained.raw` | B | 62,017 | 16,101 | 0.2596 | 0.2596..0.2596 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.response.getUpdates.100` | us | 3,826.336 | 515.097 | 0.1346 | 0.1315..0.1385 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.media.large` | us | 189.972 | 27.331 | 0.1439 | 0.1397..0.1484 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.callback` | us | 21.646 | 2.955 | 0.1365 | 0.1331..0.1369 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `access.filter.magic` | us | 0.594 | 0.325 | 0.5476 | 0.5359..0.5713 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.chat` | B | 2,838 | 1,266 | 0.4459 | 0.4447..0.4462 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.user` | B | 1,605 | 1,266 | 0.7891 | 0.7852..0.7913 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.materialised` | B | 43,377 | 14,070 | 0.3244 | 0.3242..0.3244 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.raw` | B | 64,549 | 16,213 | 0.2512 | 0.2511..0.2512 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 357.958 | 371.719 | 1.0384 | 1.0207..1.0542 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 305.141 | 320.181 | 1.0493 | 1.0439..1.0808 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 25.035 | 25.639 | 1.0241 | 0.9836..1.0559 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 19.367 | 20.099 | 1.0378 | 0.9824..1.0698 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 106.312 | 110.745 | 1.0417 | 1.0372..1.0710 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 91.764 | 97.057 | 1.0577 | 1.0414..1.0934 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 171.873 | 183.400 | 1.0671 | 1.0413..1.0858 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 155.377 | 165.807 | 1.0671 | 1.0435..1.0958 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 167.407 | 176.865 | 1.0565 | 1.0441..1.0810 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 147.117 | 157.590 | 1.0712 | 1.0312..1.1147 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_json` | us | 43.006 | 20.159 | 0.4688 | 0.4523..0.4837 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_dict` | us | 40.626 | 28.224 | 0.6947 | 0.6834..0.7111 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.pickle` | us | 101.022 | 10.356 | 0.1025 | 0.0980..0.1070 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `shortcut.answer` | us | 5.357 | 0.713 | 0.1331 | 0.1288..0.1343 |
| b-gate-2026-12-14-macos-arm64-cp313.json | macos-arm64 | cp313 | `subclass.instantiate` | us | 55.422 | 7.938 | 0.1432 | 0.1396..0.1442 |
| b-gate-2026-12-14-linux-x86_64-cp313-child-small-49189442383-1.json | linux-x86_64 | cp313 | `memory.retained.child.chat` | B | 2,919 | 1,875 | 0.6425 | 0.6408..0.6437 |
| b-gate-2026-12-14-linux-x86_64-cp313-child-small-49189442383-1.json | linux-x86_64 | cp313 | `memory.retained.child.user` | B | 1,612 | 1,878 | 1.1647 | 1.1603..1.1655 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `parse.response.getUpdates.100` | us | 4,219.371 | 646.133 | 0.1531 | 0.1497..0.1574 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `parse.update.media.large` | us | 199.015 | 32.887 | 0.1652 | 0.1631..0.1679 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `parse.update.callback` | us | 19.725 | 3.340 | 0.1693 | 0.1680..0.1734 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `access.filter.magic` | us | 0.592 | 0.252 | 0.4248 | 0.4094..0.4382 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `serialise.to_json` | us | 33.583 | 18.459 | 0.5497 | 0.5367..0.5690 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `serialise.to_dict` | us | 32.433 | 25.377 | 0.7825 | 0.7665..0.7931 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `serialise.pickle` | us | 99.303 | 11.575 | 0.1166 | 0.1148..0.1197 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `shortcut.answer` | us | 5.318 | 0.580 | 0.1090 | 0.1056..0.1121 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `subclass.instantiate` | us | 54.047 | 9.288 | 0.1719 | 0.1695..0.1730 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 413.165 | 423.734 | 1.0256 | 1.0108..1.0340 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 347.456 | 359.913 | 1.0359 | 1.0290..1.0668 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 31.234 | 28.997 | 0.9284 | 0.8972..0.9551 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 23.717 | 21.475 | 0.9055 | 0.8819..0.9453 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 117.771 | 120.633 | 1.0243 | 0.9858..1.0415 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 102.589 | 106.357 | 1.0367 | 1.0145..1.0637 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 190.125 | 200.144 | 1.0527 | 1.0410..1.0907 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 170.811 | 179.501 | 1.0509 | 1.0307..1.0885 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 192.323 | 197.912 | 1.0291 | 1.0065..1.0446 |
| b-gate-2026-12-25-linux-x86_64-cp314-timing-51865130131-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 158.344 | 168.555 | 1.0645 | 1.0318..1.0962 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `parse.response.getUpdates.100` | us | 5,903.223 | 805.568 | 0.1365 | 0.1351..0.1367 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `parse.update.media.large` | us | 277.635 | 40.294 | 0.1451 | 0.1449..0.1452 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `parse.update.callback` | us | 29.226 | 4.189 | 0.1433 | 0.1425..0.1441 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `access.filter.magic` | us | 0.786 | 0.362 | 0.4605 | 0.4492..0.4665 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `serialise.to_json` | us | 42.634 | 20.529 | 0.4815 | 0.4805..0.4836 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `serialise.to_dict` | us | 42.797 | 28.171 | 0.6582 | 0.6574..0.6596 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `serialise.pickle` | us | 146.087 | 15.399 | 0.1054 | 0.1051..0.1056 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `shortcut.answer` | us | 8.617 | 0.711 | 0.0825 | 0.0819..0.0829 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `subclass.instantiate` | us | 76.757 | 11.353 | 0.1479 | 0.1476..0.1481 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 579.108 | 619.611 | 1.0699 | 1.0593..1.0821 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 492.547 | 531.760 | 1.0796 | 1.0710..1.0886 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 42.909 | 44.533 | 1.0379 | 1.0342..1.0505 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 31.484 | 32.896 | 1.0449 | 1.0336..1.0519 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 173.337 | 185.945 | 1.0727 | 1.0636..1.0758 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 150.263 | 161.752 | 1.0765 | 1.0720..1.0801 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 280.725 | 303.792 | 1.0822 | 1.0773..1.0881 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 246.727 | 268.589 | 1.0886 | 1.0794..1.0936 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 270.812 | 291.052 | 1.0747 | 1.0652..1.0834 |
| b-gate-2026-12-25-linux-x86_64-cp313-timing-51865130131-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 237.607 | 256.312 | 1.0787 | 1.0723..1.0880 |
| b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | linux-x86_64 | cp314 | `memory.retained.materialised` | B | 42,049 | 14,212 | 0.3380 | 0.3380..0.3380 |
| b-gate-2026-12-25-linux-x86_64-cp314-memory-51865130131-1.json | linux-x86_64 | cp314 | `memory.retained.raw` | B | 62,483 | 16,101 | 0.2577 | 0.2577..0.2577 |
| b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | linux-x86_64 | cp313 | `memory.retained.materialised` | B | 41,584 | 14,167 | 0.3407 | 0.3406..0.3411 |
| b-gate-2026-12-25-linux-x86_64-cp313-memory-51865130131-1.json | linux-x86_64 | cp313 | `memory.retained.raw` | B | 62,017 | 16,100 | 0.2596 | 0.2596..0.2596 |
| b-gate-2026-12-25-linux-x86_64-cp314-child-small-51865130131-1.json | linux-x86_64 | cp314 | `memory.retained.child.chat` | B | 3,014 | 1,875 | 0.6223 | 0.6119..0.6525 |
| b-gate-2026-12-25-linux-x86_64-cp314-child-small-51865130131-1.json | linux-x86_64 | cp314 | `memory.retained.child.user` | B | 1,628 | 1,877 | 1.1528 | 1.1505..1.1545 |
| b-gate-2026-12-25-linux-x86_64-cp313-child-small-51865130131-1.json | linux-x86_64 | cp313 | `memory.retained.child.chat` | B | 2,918 | 1,877 | 0.6432 | 0.6423..0.6442 |
| b-gate-2026-12-25-linux-x86_64-cp313-child-small-51865130131-1.json | linux-x86_64 | cp313 | `memory.retained.child.user` | B | 1,614 | 1,877 | 1.1628 | 1.1607..1.1642 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `parse.response.getUpdates.100` | us | 5,629.208 | 841.099 | 0.1494 | 0.1474..0.1496 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `parse.update.media.large` | us | 276.488 | 45.621 | 0.1650 | 0.1630..0.1659 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `parse.update.callback` | us | 27.439 | 4.515 | 0.1645 | 0.1623..0.1650 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `access.filter.magic` | us | 0.814 | 0.384 | 0.4717 | 0.4677..0.4740 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `serialise.to_json` | us | 52.881 | 21.243 | 0.4017 | 0.4011..0.4049 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `serialise.to_dict` | us | 51.476 | 30.631 | 0.5951 | 0.5927..0.5973 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `serialise.pickle` | us | 142.549 | 15.149 | 0.1063 | 0.1060..0.1065 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `shortcut.answer` | us | 7.855 | 0.813 | 0.1036 | 0.1026..0.1042 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `subclass.instantiate` | us | 73.739 | 11.786 | 0.1598 | 0.1589..0.1602 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 521.101 | 529.675 | 1.0165 | 1.0018..1.0197 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 442.038 | 464.770 | 1.0514 | 1.0474..1.0611 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 36.181 | 35.448 | 0.9797 | 0.9700..1.0034 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 27.875 | 27.848 | 0.9990 | 0.9927..1.0116 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 155.601 | 162.014 | 1.0412 | 1.0343..1.0429 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 135.738 | 143.458 | 1.0569 | 1.0535..1.0632 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 255.513 | 270.098 | 1.0571 | 1.0508..1.0601 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 224.199 | 241.016 | 1.0750 | 1.0722..1.0872 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 249.254 | 260.791 | 1.0463 | 1.0401..1.0562 |
| b-gate-2026-12-26-linux-x86_64-cp314-timing-51964981184-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 216.812 | 233.435 | 1.0767 | 1.0475..1.0885 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `parse.response.getUpdates.100` | us | 7,457.813 | 1,056.376 | 0.1416 | 0.1409..0.1421 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `parse.update.media.large` | us | 348.184 | 51.429 | 0.1477 | 0.1472..0.1480 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `parse.update.callback` | us | 37.859 | 5.548 | 0.1465 | 0.1459..0.1469 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `access.filter.magic` | us | 0.946 | 0.465 | 0.4909 | 0.4813..0.4969 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `serialise.to_json` | us | 53.247 | 26.943 | 0.5060 | 0.5026..0.5073 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `serialise.to_dict` | us | 54.231 | 36.516 | 0.6733 | 0.6706..0.6760 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `serialise.pickle` | us | 202.646 | 19.681 | 0.0971 | 0.0966..0.0978 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `shortcut.answer` | us | 10.525 | 0.967 | 0.0919 | 0.0899..0.0926 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `subclass.instantiate` | us | 96.956 | 14.717 | 0.1518 | 0.1508..0.1529 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 714.807 | 788.952 | 1.1037 | 1.0973..1.1089 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 606.830 | 671.587 | 1.1067 | 1.0997..1.1130 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 54.296 | 57.251 | 1.0544 | 1.0490..1.0608 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 39.805 | 41.804 | 1.0502 | 1.0351..1.0536 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 216.033 | 237.175 | 1.0979 | 1.0890..1.1124 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 187.998 | 206.054 | 1.0960 | 1.0658..1.1054 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 347.851 | 386.140 | 1.1101 | 1.0948..1.1248 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 306.848 | 341.926 | 1.1143 | 1.1037..1.1239 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 334.798 | 375.013 | 1.1201 | 1.0960..1.1318 |
| b-gate-2026-12-26-linux-x86_64-cp313-timing-51964981184-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 296.867 | 333.819 | 1.1245 | 1.1001..1.1321 |
| b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | linux-x86_64 | cp314 | `memory.retained.materialised` | B | 42,049 | 14,226 | 0.3383 | 0.3380..0.3384 |
| b-gate-2026-12-26-linux-x86_64-cp314-memory-51964981184-1.json | linux-x86_64 | cp314 | `memory.retained.raw` | B | 62,484 | 16,100 | 0.2577 | 0.2577..0.2577 |
| b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | linux-x86_64 | cp313 | `memory.retained.materialised` | B | 41,584 | 14,167 | 0.3407 | 0.3406..0.3411 |
| b-gate-2026-12-26-linux-x86_64-cp313-memory-51964981184-1.json | linux-x86_64 | cp313 | `memory.retained.raw` | B | 62,018 | 16,101 | 0.2596 | 0.2596..0.2596 |
| b-gate-2026-12-26-linux-x86_64-cp314-child-small-51964981184-1.json | linux-x86_64 | cp314 | `memory.retained.child.chat` | B | 2,933 | 1,877 | 0.6399 | 0.6237..0.6627 |
| b-gate-2026-12-26-linux-x86_64-cp314-child-small-51964981184-1.json | linux-x86_64 | cp314 | `memory.retained.child.user` | B | 1,630 | 1,876 | 1.1512 | 1.1486..1.1531 |
| b-gate-2026-12-26-linux-x86_64-cp313-child-small-51964981184-1.json | linux-x86_64 | cp313 | `memory.retained.child.chat` | B | 2,918 | 1,874 | 0.6424 | 0.6119..0.6434 |
| b-gate-2026-12-26-linux-x86_64-cp313-child-small-51964981184-1.json | linux-x86_64 | cp313 | `memory.retained.child.user` | B | 1,613 | 1,875 | 1.1622 | 1.1610..1.1653 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.response.getUpdates.100` | us | 4,017.882 | 515.729 | 0.1284 | 0.1236..0.1311 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.update.media.large` | us | 206.486 | 27.277 | 0.1321 | 0.1314..0.1328 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.update.callback` | us | 22.928 | 3.006 | 0.1311 | 0.1250..0.1319 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `access.filter.magic` | us | 0.675 | 0.312 | 0.4624 | 0.4611..0.4715 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.child.chat` | B | 2,853 | 1,263 | 0.4428 | 0.4416..0.4438 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.child.user` | B | 1,618 | 1,264 | 0.7812 | 0.7776..0.7845 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.materialised` | B | 43,840 | 14,115 | 0.3220 | 0.3219..0.3221 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.raw` | B | 65,013 | 16,204 | 0.2492 | 0.2492..0.2493 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 397.623 | 415.152 | 1.0441 | 1.0394..1.0663 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 346.269 | 355.195 | 1.0258 | 1.0182..1.0290 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 29.003 | 28.945 | 0.9980 | 0.9781..1.0488 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 21.959 | 22.298 | 1.0154 | 1.0001..1.0363 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 118.034 | 124.285 | 1.0530 | 1.0358..1.0865 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 102.572 | 107.948 | 1.0524 | 1.0427..1.0663 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 190.910 | 203.133 | 1.0640 | 1.0476..1.0901 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 170.617 | 179.338 | 1.0511 | 1.0421..1.0586 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 184.476 | 198.302 | 1.0750 | 1.0527..1.0884 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 164.789 | 173.660 | 1.0538 | 1.0504..1.0607 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.to_json` | us | 42.762 | 19.599 | 0.4583 | 0.4570..0.4601 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.to_dict` | us | 40.528 | 28.036 | 0.6918 | 0.6771..0.7094 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.pickle` | us | 103.476 | 10.321 | 0.0997 | 0.0955..0.1013 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `shortcut.answer` | us | 5.534 | 0.743 | 0.1343 | 0.1334..0.1411 |
| b-gate-2026-12-26-macos-arm64-cp314.json | macos-arm64 | cp314 | `subclass.instantiate` | us | 58.662 | 7.883 | 0.1344 | 0.1320..0.1376 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.update.realistic` | us | 63.171 | 8.067 | 0.1277 | 0.1262..0.1302 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.update.text.small` | us | 13.514 | 1.557 | 0.1152 | 0.1150..0.1160 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.response.getUpdates.100.spike` | us | 4,455.557 | 520.585 | 0.1168 | 0.1167..0.1187 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.response.sendMessage` | us | 13.221 | 1.222 | 0.0924 | 0.0902..0.0958 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.response.getUpdates.100` | us | 4,425.001 | 508.903 | 0.1150 | 0.1124..0.1154 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.update.media.large` | us | 230.965 | 27.573 | 0.1194 | 0.1167..0.1216 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `parse.update.callback` | us | 24.691 | 3.042 | 0.1232 | 0.1216..0.1236 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `access.first.update.realistic` | us | 1.500 | 1.267 | 0.8444 | 0.8244..0.8901 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `access.first.update.text.small` | us | 0.674 | 0.813 | 1.2068 | 1.1745..1.2175 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `access.warm.update.realistic` | us | 1.419 | 0.896 | 0.6314 | 0.6290..0.6409 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `access.warm.update.text.small` | us | 0.676 | 0.644 | 0.9536 | 0.9366..0.9598 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `access.filter.magic` | us | 0.737 | 0.449 | 0.6093 | 0.5948..0.6198 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.untouched` | B | 43,392 | 8,370 | 0.1929 | 0.1929..0.1930 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.typical-access` | B | 43,393 | 9,589 | 0.2210 | 0.2209..0.2210 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.child` | B | 41,949 | 7,649 | 0.1823 | 0.1823..0.1824 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.child.chat` | B | 2,848 | 1,265 | 0.4442 | 0.4432..0.4455 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.child.user` | B | 1,608 | 1,265 | 0.7866 | 0.7841..0.7890 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.materialised` | B | 43,394 | 14,304 | 0.3296 | 0.3296..0.3298 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.retained.raw` | B | 64,566 | 16,257 | 0.2518 | 0.2517..0.2518 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `memory.sustained-gc` | us | 64.313 | 8.279 | 0.1287 | 0.1286..0.1288 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 27.732 | 27.959 | 1.0082 | 1.0026..1.0168 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 21.587 | 21.319 | 0.9876 | 0.9551..1.0339 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 114.829 | 121.336 | 1.0567 | 1.0540..1.0578 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 100.847 | 105.970 | 1.0508 | 1.0406..1.0716 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 187.869 | 201.913 | 1.0748 | 1.0494..1.0966 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 167.930 | 176.097 | 1.0486 | 1.0419..1.0626 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 182.405 | 196.796 | 1.0789 | 1.0481..1.0993 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 160.106 | 173.275 | 1.0823 | 1.0570..1.1111 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 386.330 | 403.389 | 1.0442 | 1.0417..1.0495 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 332.600 | 345.929 | 1.0401 | 1.0128..1.0630 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 27.706 | 28.215 | 1.0184 | 1.0131..1.0251 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 21.648 | 22.178 | 1.0245 | 0.9727..1.0585 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 115.425 | 122.880 | 1.0646 | 1.0549..1.0743 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 100.290 | 107.564 | 1.0725 | 1.0333..1.0896 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 187.497 | 205.480 | 1.0959 | 1.0772..1.1477 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 167.695 | 179.932 | 1.0730 | 1.0501..1.0958 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 182.214 | 195.830 | 1.0747 | 1.0654..1.0852 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 161.389 | 171.667 | 1.0637 | 1.0354..1.0947 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `encode.request.sendMessage.plain` | us | 9.971 | 0.503 | 0.0505 | 0.0500..0.0508 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `encode.request.sendMessage.defaults` | us | 17.832 | 0.600 | 0.0337 | 0.0333..0.0350 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `serialise.to_json` | us | 41.993 | 20.351 | 0.4846 | 0.4630..0.4901 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `serialise.to_dict` | us | 42.864 | 26.461 | 0.6173 | 0.6156..0.6259 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `serialise.pickle` | us | 107.359 | 10.540 | 0.0982 | 0.0956..0.1010 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `shortcut.answer` | us | 6.603 | 0.679 | 0.1028 | 0.1022..0.1033 |
| b-gate-2026-12-27-macos-arm64-cp311.json | macos-arm64 | cp311 | `subclass.instantiate` | us | 63.976 | 7.977 | 0.1247 | 0.1208..0.1269 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.update.realistic` | us | 63.965 | 8.215 | 0.1284 | 0.1278..0.1299 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.update.text.small` | us | 14.451 | 1.598 | 0.1106 | 0.1087..0.1138 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.response.getUpdates.100.spike` | us | 4,486.143 | 540.650 | 0.1205 | 0.1160..0.1239 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.response.sendMessage` | us | 13.797 | 1.260 | 0.0913 | 0.0908..0.0919 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.response.getUpdates.100` | us | 4,473.102 | 522.015 | 0.1167 | 0.1130..0.1188 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.update.media.large` | us | 220.009 | 27.585 | 0.1254 | 0.1233..0.1267 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `parse.update.callback` | us | 25.517 | 3.053 | 0.1196 | 0.1180..0.1210 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `access.first.update.realistic` | us | 1.667 | 1.262 | 0.7573 | 0.7534..0.7636 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `access.first.update.text.small` | us | 0.766 | 0.782 | 1.0210 | 1.0018..1.0552 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `access.warm.update.realistic` | us | 1.645 | 0.927 | 0.5633 | 0.5547..0.5684 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `access.warm.update.text.small` | us | 0.786 | 0.661 | 0.8406 | 0.7969..0.8673 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `access.filter.magic` | us | 0.681 | 0.322 | 0.4722 | 0.4634..0.4768 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.untouched` | B | 44,418 | 8,441 | 0.1900 | 0.1900..0.1901 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.typical-access` | B | 44,410 | 9,717 | 0.2188 | 0.2187..0.2189 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.child` | B | 43,490 | 7,629 | 0.1754 | 0.1753..0.1756 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.child.chat` | B | 2,856 | 1,247 | 0.4368 | 0.4352..0.4406 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.child.user` | B | 1,733 | 1,257 | 0.7253 | 0.7149..0.7327 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.materialised` | B | 44,413 | 14,839 | 0.3341 | 0.3340..0.3342 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.retained.raw` | B | 64,931 | 16,974 | 0.2614 | 0.2614..0.2615 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `memory.sustained-gc` | us | 64.362 | 8.418 | 0.1308 | 0.1307..0.1309 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 30.050 | 29.650 | 0.9867 | 0.9748..1.0084 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 23.429 | 23.328 | 0.9957 | 0.9518..1.0336 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 125.357 | 129.953 | 1.0367 | 1.0286..1.0493 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 108.189 | 116.229 | 1.0743 | 1.0232..1.0869 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 203.464 | 213.368 | 1.0487 | 1.0430..1.0533 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 181.038 | 189.216 | 1.0452 | 1.0418..1.0838 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 196.790 | 207.631 | 1.0551 | 1.0436..1.0575 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 173.773 | 183.787 | 1.0576 | 1.0397..1.1026 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 428.298 | 436.595 | 1.0194 | 1.0105..1.0297 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 366.622 | 378.955 | 1.0336 | 1.0133..1.0545 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 30.105 | 30.173 | 1.0023 | 0.9995..1.0106 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 23.453 | 23.624 | 1.0073 | 0.9559..1.0483 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 125.221 | 130.259 | 1.0402 | 1.0339..1.0464 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 108.900 | 114.181 | 1.0485 | 1.0253..1.0870 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 203.903 | 213.831 | 1.0487 | 1.0396..1.0645 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 179.069 | 188.978 | 1.0553 | 1.0419..1.0963 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 196.887 | 207.703 | 1.0549 | 1.0508..1.0593 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 172.753 | 183.761 | 1.0637 | 1.0470..1.0923 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `encode.request.sendMessage.plain` | us | 8.785 | 0.564 | 0.0642 | 0.0640..0.0643 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `encode.request.sendMessage.defaults` | us | 15.544 | 0.661 | 0.0425 | 0.0423..0.0437 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `serialise.to_json` | us | 54.110 | 19.910 | 0.3680 | 0.3560..0.3737 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `serialise.to_dict` | us | 54.373 | 26.495 | 0.4873 | 0.4750..0.4996 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `serialise.pickle` | us | 109.177 | 10.242 | 0.0938 | 0.0936..0.0941 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `shortcut.answer` | us | 6.805 | 0.790 | 0.1161 | 0.1146..0.1217 |
| b-gate-2026-12-27-macos-arm64-cp314t.json | macos-arm64 | cp314t | `subclass.instantiate` | us | 64.247 | 8.031 | 0.1250 | 0.1245..0.1255 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.update.realistic` | us | 57.877 | 7.996 | 0.1382 | 0.1375..0.1394 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.update.text.small` | us | 12.456 | 1.597 | 0.1282 | 0.1248..0.1303 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.response.getUpdates.100.spike` | us | 4,024.297 | 535.233 | 0.1330 | 0.1307..0.1334 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.response.sendMessage` | us | 11.937 | 1.245 | 0.1043 | 0.1028..0.1047 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.response.getUpdates.100` | us | 4,007.680 | 514.865 | 0.1285 | 0.1238..0.1316 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.update.media.large` | us | 203.688 | 27.187 | 0.1335 | 0.1323..0.1343 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `parse.update.callback` | us | 23.271 | 3.010 | 0.1293 | 0.1260..0.1322 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `access.first.update.realistic` | us | 1.339 | 1.159 | 0.8655 | 0.8495..0.8818 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `access.first.update.text.small` | us | 0.601 | 0.711 | 1.1836 | 1.1548..1.1885 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `access.warm.update.realistic` | us | 1.301 | 0.814 | 0.6257 | 0.6194..0.6387 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `access.warm.update.text.small` | us | 0.598 | 0.573 | 0.9574 | 0.9474..0.9669 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `access.filter.magic` | us | 0.658 | 0.291 | 0.4429 | 0.4384..0.4586 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.untouched` | B | 43,683 | 8,342 | 0.1910 | 0.1909..0.1910 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.typical-access` | B | 43,683 | 9,562 | 0.2189 | 0.2189..0.2190 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.child` | B | 42,214 | 7,643 | 0.1811 | 0.1810..0.1812 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.child.chat` | B | 2,844 | 1,264 | 0.4445 | 0.4421..0.4487 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.child.user` | B | 1,614 | 1,261 | 0.7811 | 0.7800..0.7890 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.materialised` | B | 43,684 | 14,121 | 0.3232 | 0.3232..0.3233 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.retained.raw` | B | 64,860 | 16,051 | 0.2475 | 0.2474..0.2475 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `memory.sustained-gc` | us | 58.572 | 8.249 | 0.1408 | 0.1406..0.1412 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 27.926 | 27.503 | 0.9849 | 0.9814..0.9891 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 22.101 | 21.511 | 0.9733 | 0.9518..1.0079 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 118.342 | 119.819 | 1.0125 | 1.0083..1.0226 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 102.312 | 108.201 | 1.0576 | 1.0236..1.0624 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 190.120 | 197.886 | 1.0408 | 1.0330..1.0639 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 168.855 | 174.817 | 1.0353 | 1.0205..1.0678 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 185.679 | 192.662 | 1.0376 | 1.0313..1.0416 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 164.091 | 169.233 | 1.0313 | 1.0173..1.0625 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 396.668 | 402.379 | 1.0144 | 0.9891..1.0429 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 339.946 | 345.080 | 1.0151 | 1.0052..1.0340 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 28.274 | 27.845 | 0.9848 | 0.9634..1.0312 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 21.801 | 21.340 | 0.9788 | 0.9697..0.9979 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 117.872 | 122.191 | 1.0366 | 1.0157..1.0504 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 102.280 | 104.889 | 1.0255 | 1.0194..1.0333 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 191.801 | 197.719 | 1.0309 | 1.0170..1.0559 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 168.331 | 174.049 | 1.0340 | 1.0315..1.0470 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 182.478 | 191.637 | 1.0502 | 1.0128..1.0574 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 163.960 | 175.515 | 1.0705 | 1.0369..1.0850 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `encode.request.sendMessage.plain` | us | 7.941 | 0.491 | 0.0619 | 0.0612..0.0631 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `encode.request.sendMessage.defaults` | us | 14.348 | 0.589 | 0.0411 | 0.0407..0.0413 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `serialise.to_json` | us | 43.699 | 19.979 | 0.4572 | 0.4549..0.4625 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `serialise.to_dict` | us | 41.593 | 28.386 | 0.6825 | 0.6667..0.6926 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `serialise.pickle` | us | 107.788 | 10.201 | 0.0946 | 0.0932..0.0954 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `shortcut.answer` | us | 5.577 | 0.672 | 0.1204 | 0.1169..0.1213 |
| b-gate-2026-12-27-macos-arm64-cp315.json | macos-arm64 | cp315 | `subclass.instantiate` | us | 58.650 | 8.036 | 0.1370 | 0.1366..0.1374 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.update.realistic` | us | 58.923 | 7.233 | 0.1228 | 0.1224..0.1232 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.update.text.small` | us | 12.941 | 1.431 | 0.1106 | 0.1070..0.1169 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.response.getUpdates.100.spike` | us | 4,244.921 | 524.286 | 0.1235 | 0.1218..0.1271 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.response.sendMessage` | us | 12.562 | 1.093 | 0.0870 | 0.0846..0.0886 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.response.getUpdates.100` | us | 4,248.827 | 502.208 | 0.1182 | 0.1146..0.1216 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.update.media.large` | us | 213.848 | 23.998 | 0.1122 | 0.1120..0.1134 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `parse.update.callback` | us | 24.059 | 2.917 | 0.1212 | 0.1162..0.1226 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `access.first.update.realistic` | us | 1.728 | 1.239 | 0.7169 | 0.6739..0.7609 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `access.first.update.text.small` | us | 0.759 | 0.785 | 1.0354 | 1.0080..1.0767 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `access.warm.update.realistic` | us | 1.753 | 0.881 | 0.5029 | 0.4731..0.5403 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `access.warm.update.text.small` | us | 0.744 | 0.652 | 0.8761 | 0.8308..0.8822 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `access.filter.magic` | us | 0.672 | 0.345 | 0.5128 | 0.4984..0.5243 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.untouched` | B | 41,584 | 8,189 | 0.1969 | 0.1969..0.1969 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.typical-access` | B | 41,584 | 9,426 | 0.2267 | 0.2267..0.2267 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.child` | B | 40,784 | 8,135 | 0.1995 | 0.1991..0.1995 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.child.chat` | B | 2,933 | 1,641 | 0.5594 | 0.5583..0.5670 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.child.user` | B | 1,475 | 1,641 | 1.1127 | 1.1124..1.1151 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.materialised` | B | 41,584 | 14,166 | 0.3407 | 0.3406..0.3407 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.retained.raw` | B | 62,018 | 16,053 | 0.2588 | 0.2588..0.2589 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `memory.sustained-gc` | us | 60.959 | 7.459 | 0.1224 | 0.1223..0.1225 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 29.292 | 30.033 | 1.0253 | 1.0174..1.0313 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 22.488 | 23.072 | 1.0260 | 0.9803..1.0547 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 125.485 | 131.584 | 1.0486 | 1.0396..1.0646 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 109.060 | 116.083 | 1.0644 | 1.0553..1.0858 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 207.604 | 218.972 | 1.0548 | 1.0304..1.0790 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 179.818 | 191.675 | 1.0659 | 1.0600..1.1026 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 202.589 | 210.285 | 1.0380 | 1.0330..1.0511 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 174.044 | 186.860 | 1.0736 | 1.0637..1.1002 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 427.936 | 437.492 | 1.0223 | 1.0115..1.0290 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 362.736 | 378.048 | 1.0422 | 1.0199..1.0612 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 29.472 | 30.264 | 1.0268 | 1.0207..1.0290 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 22.783 | 23.360 | 1.0253 | 0.9969..1.0606 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 126.115 | 130.973 | 1.0385 | 1.0352..1.0440 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 108.733 | 114.999 | 1.0576 | 1.0458..1.0827 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 205.856 | 216.532 | 1.0519 | 1.0355..1.0616 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 181.624 | 193.452 | 1.0651 | 1.0513..1.0844 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 200.731 | 210.410 | 1.0482 | 1.0389..1.0551 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 174.886 | 188.317 | 1.0768 | 1.0549..1.0971 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `encode.request.sendMessage.plain` | us | 8.757 | 0.453 | 0.0517 | 0.0510..0.0524 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `encode.request.sendMessage.defaults` | us | 16.248 | 0.520 | 0.0320 | 0.0312..0.0323 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `serialise.to_json` | us | 43.999 | 14.195 | 0.3226 | 0.3157..0.3285 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `serialise.to_dict` | us | 46.021 | 20.976 | 0.4558 | 0.4530..0.4573 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `serialise.pickle` | us | 122.875 | 9.981 | 0.0812 | 0.0805..0.0840 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `shortcut.answer` | us | 5.855 | 0.631 | 0.1078 | 0.1062..0.1097 |
| b-gate-2026-12-27-linux-arm64-cp313.json | linux-arm64 | cp313 | `subclass.instantiate` | us | 60.310 | 7.052 | 0.1169 | 0.1144..0.1195 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.update.realistic` | us | 66.131 | 7.559 | 0.1143 | 0.1108..0.1204 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.update.text.small` | us | 13.587 | 1.431 | 0.1053 | 0.1049..0.1059 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.response.getUpdates.100.spike` | us | 4,614.422 | 534.137 | 0.1158 | 0.1095..0.1171 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.response.sendMessage` | us | 13.037 | 1.160 | 0.0890 | 0.0882..0.0900 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.response.getUpdates.100` | us | 4,701.462 | 505.800 | 0.1076 | 0.1025..0.1098 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.update.media.large` | us | 233.347 | 23.884 | 0.1024 | 0.0991..0.1082 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `parse.update.callback` | us | 25.526 | 2.783 | 0.1090 | 0.1049..0.1115 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `access.first.update.realistic` | us | 2.033 | 1.295 | 0.6370 | 0.6074..0.6576 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `access.first.update.text.small` | us | 0.811 | 0.792 | 0.9775 | 0.9363..1.0080 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `access.warm.update.realistic` | us | 1.797 | 0.912 | 0.5073 | 0.4901..0.5328 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `access.warm.update.text.small` | us | 0.828 | 0.654 | 0.7895 | 0.7733..0.8292 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `access.filter.magic` | us | 0.728 | 0.336 | 0.4607 | 0.4599..0.4643 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.untouched` | B | 42,049 | 8,189 | 0.1947 | 0.1947..0.1947 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.typical-access` | B | 42,049 | 9,425 | 0.2241 | 0.2241..0.2241 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.child` | B | 41,353 | 8,135 | 0.1967 | 0.1962..0.1973 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.child.chat` | B | 2,926 | 1,648 | 0.5631 | 0.5586..0.6001 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.child.user` | B | 1,486 | 1,643 | 1.1060 | 1.1042..1.1085 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.materialised` | B | 42,049 | 14,212 | 0.3380 | 0.3380..0.3380 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.retained.raw` | B | 62,484 | 16,053 | 0.2569 | 0.2569..0.2569 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `memory.sustained-gc` | us | 65.288 | 7.638 | 0.1170 | 0.1169..0.1171 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=on]` | us | 30.982 | 30.628 | 0.9886 | 0.9571..0.9980 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=off]` | us | 24.588 | 23.834 | 0.9693 | 0.9578..0.9823 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | us | 126.944 | 134.478 | 1.0594 | 1.0550..1.0650 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | us | 111.725 | 116.045 | 1.0387 | 1.0138..1.0444 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=on]` | us | 208.548 | 219.547 | 1.0527 | 1.0252..1.0585 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=off]` | us | 185.085 | 193.131 | 1.0435 | 1.0375..1.0451 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | us | 203.754 | 214.857 | 1.0545 | 1.0286..1.0859 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | us | 179.197 | 187.453 | 1.0461 | 1.0415..1.0506 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 434.453 | 449.342 | 1.0343 | 1.0165..1.0432 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 373.771 | 387.537 | 1.0368 | 1.0281..1.0560 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 31.114 | 30.937 | 0.9943 | 0.9828..1.0033 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 24.732 | 24.288 | 0.9820 | 0.9545..1.0146 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 129.051 | 134.543 | 1.0426 | 1.0178..1.0578 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 113.266 | 118.674 | 1.0477 | 1.0320..1.0753 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 210.238 | 220.525 | 1.0489 | 1.0420..1.0577 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 187.800 | 196.834 | 1.0481 | 1.0124..1.0697 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 204.211 | 214.247 | 1.0491 | 1.0303..1.0529 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 180.538 | 190.949 | 1.0577 | 1.0360..1.0679 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `encode.request.sendMessage.plain` | us | 8.860 | 0.469 | 0.0529 | 0.0517..0.0532 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `encode.request.sendMessage.defaults` | us | 16.180 | 0.542 | 0.0335 | 0.0324..0.0338 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `serialise.to_json` | us | 44.848 | 13.989 | 0.3119 | 0.3049..0.3187 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `serialise.to_dict` | us | 44.745 | 21.259 | 0.4751 | 0.4694..0.4757 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `serialise.pickle` | us | 124.722 | 9.903 | 0.0794 | 0.0768..0.0813 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `shortcut.answer` | us | 6.329 | 0.625 | 0.0987 | 0.0978..0.1003 |
| b-gate-2026-12-27-linux-arm64-cp314.json | linux-arm64 | cp314 | `subclass.instantiate` | us | 65.118 | 7.229 | 0.1110 | 0.1083..0.1132 |

Cost, `b-gate-2026-12-09-linux-x86_64-cp313-cost-48379919772-1.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 20.505 | s |
| helper-edit rebuild, dev (median of 3) | 2.655 | s |
| .so size, dev | 38658680 | B |
| cold build, release | 29.386 | s |
| helper-edit rebuild, release (median of 3) | 15.73 | s |
| .so size, release | 2210536 | B |
| _core import, release (median of 7 processes) | 0.817 | ms |
| _core import footprint, release (median of 7) | 162828288 | B |
| codegen units, release (-C save-temps) | 0 |  |
| unit object size, total | 0 | B |
| unit object size, largest | 0 | B |
| unit object size, median | 0 | B |

Cost, `b-gate-2026-12-14-linux-x86_64-cp313-cost-49189442383-1.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 20.92 | s |
| helper-edit rebuild, dev (median of 3) | 2.462 | s |
| .so size, dev | 38658680 | B |
| cold build, release | 29.236 | s |
| helper-edit rebuild, release (median of 3) | 14.99 | s |
| .so size, release | 2210536 | B |
| _core import, release (median of 7 processes) | 0.773 | ms |
| _core import footprint, release (median of 7) | 159965184 | B |
| codegen units, release (-C save-temps) | 0 |  |
| unit object size, total | 0 | B |
| unit object size, largest | 0 | B |
| unit object size, median | 0 | B |

Cost, `b-gate-2026-12-25-linux-x86_64-cp313-cost-51865130131-1.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 13.366 | s |
| helper-edit rebuild, dev (median of 3) | 1.862 | s |
| .so size, dev | 38658680 | B |
| cold build, release | 18.817 | s |
| helper-edit rebuild, release (median of 3) | 9.806 | s |
| .so size, release | 2210536 | B |
| _core import, release (median of 7 processes) | 0.552 | ms |
| _core import footprint, release (median of 7) | 159756288 | B |
| codegen units, release (-C save-temps) | 0 |  |
| unit object size, total | 0 | B |
| unit object size, largest | 0 | B |
| unit object size, median | 0 | B |

Cost, `b-gate-2026-12-26-linux-x86_64-cp313-cost-51964981184-1.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 20.948 | s |
| helper-edit rebuild, dev (median of 3) | 2.441 | s |
| .so size, dev | 38658680 | B |
| cold build, release | 29.865 | s |
| helper-edit rebuild, release (median of 3) | 15.118 | s |
| .so size, release | 2210536 | B |
| _core import, release (median of 7 processes) | 0.772 | ms |
| _core import footprint, release (median of 7) | 160071680 | B |
| codegen units, release (-C save-temps) | 0 |  |
| unit object size, total | 0 | B |
| unit object size, largest | 0 | B |
| unit object size, median | 0 | B |

Cost, `b-gate-2026-12-27-macos-arm64-cp313-cost.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 15.63 | s |
| helper-edit rebuild, dev (median of 3) | 1.424 | s |
| .so size, dev | 10882608 | B |
| cold build, release | 15.571 | s |
| helper-edit rebuild, release (median of 3) | 6.685 | s |
| .so size, release | 2004608 | B |
| _core import, release (median of 7 processes) | 0.999 | ms |
| _core import footprint, release (median of 7) | 145211512 | B |
| codegen units, release (-C save-temps) | 0 |  |
| unit object size, total | 0 | B |
| unit object size, largest | 0 | B |
| unit object size, median | 0 | B |

Cost, `b-gate-2026-12-27-macos-arm64-cp313-cost-2.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 11.497 | s |
| helper-edit rebuild, dev (median of 3) | 1.384 | s |
| .so size, dev | 10882608 | B |
| cold build, release | 14.726 | s |
| helper-edit rebuild, release (median of 3) | 6.788 | s |
| .so size, release | 2004608 | B |
| _core import, release (median of 7 processes) | 0.985 | ms |
| _core import footprint, release (median of 7) | 145408144 | B |
| codegen units, release (-C save-temps) | 16 |  |
| unit object size, total | 3276384 | B |
| unit object size, largest | 320312 | B |
| unit object size, median | 198844.0 | B |
<!-- judge:end -->

## B-04 opaque fields

Decoded as `Kind::Opaque` raw ranges (readable only through `.raw`), 104 fields in 5 types. `gate.toml:375-376` sets `update_fields = ["message", "edited_message", "channel_post", "callback_query"]`; no gated fixture sets an opaque field (`crates/aiogram-core/src/decode/tests/spike.rs:40`).

| Type | Count | Source | Fields (generated table line) |
|---|---|---|---|
| Update | 25 | `crates/aiogram-core/src/generated/types/update.rs:87-112` | edited_channel_post@87 business_connection@88 business_message@89 edited_business_message@90 deleted_business_messages@91 guest_message@92 message_reaction@93 message_reaction_count@94 inline_query@95 chosen_inline_result@96 shipping_query@98 pre_checkout_query@99 purchased_paid_media@100 poll@101 poll_answer@102 my_chat_member@103 chat_member@104 chat_join_request@105 chat_boost@106 removed_chat_boost@107 managed_bot@108 subscription@109 stopped_message_generation@110 widget_query@111 shared_widget_query@112 |
| Message | 71 | `crates/aiogram-core/src/generated/types/message.rs:279-402` | direct_messages_topic@279 external_reply@291 reply_to_story@293 suggested_post_info@309 animation@311 audio@312 document@313 live_photo@314 paid_media@315 sticker@317 story@318 video@319 video_note@320 voice@321 checklist@326 contact@327 dice@328 game@329 poll@330 venue@331 location@332 chat_owner_left@335 chat_owner_changed@336 message_auto_delete_timer_changed@344 (multi-line entry) invoice@352 successful_payment@353 refunded_payment@354 users_shared@355 chat_shared@356 gift@357 unique_gift@358 gift_upgrade_sent@359 write_access_allowed@361 passport_data@362 proximity_alert_triggered@363 boost_added@364 chat_background_set@365 checklist_tasks_done@366 checklist_tasks_added@367 direct_message_price_changed@368 forum_topic_created@369 forum_topic_edited@370 forum_topic_closed@371 forum_topic_reopened@372 general_forum_topic_hidden@373 general_forum_topic_unhidden@374 giveaway_created@375 giveaway@376 giveaway_winners@377 giveaway_completed@378 managed_bot_created@379 paid_message_price_changed@380 poll_option_added@381 poll_option_deleted@382 suggested_post_approved@383 suggested_post_approval_failed@384 suggested_post_declined@385 suggested_post_paid@386 suggested_post_refunded@387 video_chat_scheduled@388 video_chat_started@389 video_chat_ended@390 video_chat_participants_invited@391 web_app_data@392 rich_message@394 community_chat_added@397 community_chat_removed@398 community_chat_joined@399 widget@400 paid_messages_waived@401 ton_wallet_transfer@402 |
| InlineKeyboardButton | 6 | `crates/aiogram-core/src/generated/types/inline_keyboard_button.rs:57-65` | web_app@57 login_url@58 switch_inline_query_chosen_chat@61 copy_text@62 callback_game@63 disabled@65 |
| TextQuote | 1 | `crates/aiogram-core/src/generated/types/text_quote.rs:32` | rich_texts@32 |
| ReplyParameters | 1 | `crates/aiogram-core/src/generated/types/reply_parameters.rs:50` | quote_rich_texts@50 |

Reading one raises `NotImplementedError("spike: <Type> not in spike set")` (B-05 views, `tests/test_core/test_views.py:320`). Tables derive from the 3.x `.butcher` entity.json at 2a678e8e (Bot API 10.5).

## Decide choices of the spike plans (B-00..B-14)

The Notes sections of B-02 and B-04..B-12, B-14 are empty in the plan files; their choices are recorded in the merged PR bodies. "Not signed off separately" means the choice was taken in the PR (plan-gate decision or plan default) and no sign-off line exists.

| Plan | Choice | Source | Sign-off |
|---|---|---|---|
| B-00 | Gate spec: parse >=3x per workload and per platform x interpreter, no aggregate; gated batch `response.getUpdates.100.spike`; first access <=2x, warm access <=1.6x (plain getter, not `.raw`); memory >=4x with fresh-subprocess current RSS (statm Linux, `phys_footprint` macOS) minus empty subprocess, / N=100000; retained child `result[1].message`; "no slower" = per cell upper 95% bootstrap bound <=1.05 and median of cell ratios <=1.00; dispatch `routing.52-handlers`; 3.x median off by >10% from the frozen baseline = run INVALID; gated cp313, cp314, linux-x86_64 and macos-arm64 | #2131, `benchmarks/b_gate/README.md:60-140`, `gate.toml` | signed off 2026-11-29 (`README.md:6`, `gate.toml:13`) |
| B-01 | `aiogram/__meta__.py` stays the version source; `scripts/bump_version.py` also writes static `version` in `pyproject.toml` and `crates/aiogram-core/Cargo.toml`; `make bump` refreshes `Cargo.lock` and `uv.lock`; `test_build.py` asserts equality | #2028 | taken in the PR, not signed off separately |
| B-02 | RSS estimator reads current RSS (as `gate.toml`), not peak `getrusage`; 3.x side of the gate workloads built here, dispatch left to B-12 (frozen baselines have no dispatch rows); `--cases gate`; timing runs on the `alloc-stats` build; Linux baselines from an OrbStack linux/arm64 container (informational); no linux-x86_64 baseline | #2139 | taken in the PR, not signed off separately |
| B-03 | Duplicate JSON keys: last wins, null included. Lone surrogates: decode error at the nearest known field with byte offset. Input aliases: both wire and Python names accepted on every input path (changed from the plan default, which was ctor/from_dict only); last wins when both are sent. Intern table static and sorted; `From<DecodeError> for PyErr` gives `ValueError`. `null` for an optional field = `None` with the present bit set; `null` for a required field = missing-field error | #2052, plan Notes `B-03:117-134` | aliases, intern table and `ValueError` mapping signed off 2026-11-21 (B-03 Notes); the rest taken in the PR, not signed off separately |
| B-04 | Message and Update field tables complete; out-of-set fields are `Kind::Opaque` raw ranges, readable only via `.raw` (B-05 attribute raises `NotImplementedError("spike: <Type> not in spike set")`); deprecated 3.x fields dropped; boxed cold struct only for MessageEntity and InlineKeyboardButton; Update event = first entry of the sorted cold vec in Bot API table order; ints i64 except i32 for MessageEntity.offset/length, PhotoSize.width/height, TextQuote.position, ReplyParameters.quote_position | #2135 | taken in the PR, not signed off separately |
| B-05 | `Arc<Doc>` + pointer ownership; hand-written `src/views/`; D105 deferred (no `__getattr__`: pyo3 0.30 replaces `tp_getattro`, ~3.5 ns per hit); `Unknown...` union members raise `NotImplementedError` until C-19; failed update keeps `update_id` or None, `raw_json` bytes, `routing_keys()` all None, `decode_error` = `UpdateDecodeError`; freelist = 64 removed after review (pyo3 0.30 freelist skips `PyObject_GC_Track`, cycles leak); `RoutingKeys.command` is a 4-tuple (prefix, name, mention, args) | #2144 | taken in the PR, not signed off separately |
| B-06 | Bound seeding only when bindings are equal; pickling a bound object drops the binding; pickle form `(aiogram._core.views._load, (name, raw_json))` instead of `type(obj)._from_json` (views claim `aiogram.types` while pydantic classes still live there); `timedelta` in a type date field raises `TypeError`; `replace` keeps the bot; explicit `Default(...)` unsets; opaque fields count as hashable. Follow-up: explicit `None` on fields with a bot default (ReplyParameters 2, LinkPreviewOptions 4) is kept as a `null` member | #2151; follow-up #2186 | taken in the PR, not signed off separately |
| B-07 | `as_(bot)` with the view's own bot returns `self`; `as_(None)` returns an unbound view; `routing_keys()` recomputed on a rebound update; `bot` typed `Any` in stubs; bench `shortcut` guard raises Missing until B-09 | #2161 | taken in the PR, not signed off separately |
| B-08 | Instantiation from Rust through pyo3 doc-hidden `impl_::pymethods::tp_new_impl` (not semver-stable; `Cargo.lock` pins 0.30.1); late `register` allowed on free-threaded builds (per-class `AtomicPtr` slot); explicit class wins at the root; `register(B, B)` resets; pickle `(_load, (name, raw_json, cls), state)`; only concrete native classes registrable | #2162 | taken in the PR, not signed off separately |
| B-09 | `SpikeBot` shim in `benchmarks/adapters/aiogram4.py`; method = data + one `method!` call under `generated/methods/` and `methods/`; approved differences from the 3x-09 body: `disable_web_page_preview` not sent; `timedelta` = absolute now+delta (PD-11); D99 warning once per (method, name) | #2182 | taken in the PR, not signed off separately |
| B-10 | Glue-crate experiment not run: incremental debug rebuild after a helper edit 1.35-2.9 s against a 30 s threshold; a 12-type crate does not extrapolate to ~665 classes, I-06 re-measures; `multiple-pymethods` collisions caught only by Rust name, so `test_build.py` forbids renames in `*_ext.rs`. Measured on an M2 Pro substitute host (no A-05 reference host defined) | #2152 | taken in the PR, not signed off separately |
| B-11 | Non-blocking TSan job `.github/workflows/tsan.yml` (pushes to dev-4.x touching the crate, and manual); the planned 10 000-level drop test replaced by Rust test `depth.rs::deepest_tree_decodes_and_drops_on_a_small_stack` and a Python 10 000-level input that fails cleanly (decode stops at depth 128); `_alloc_stats()` assertions run only on an `alloc-stats` build | #2196 | taken in the PR, not signed off separately |
| B-12 | Native side imports the tag code from a renamed scratch copy `aiogram_tag` (with `magic_filter_tag`, because the tag pins magic-filter 1.0.12 and dev-4.x 2.0.0), since dev-4.x dispatcher/filters/fsm/types differ from the tag; ABC shims; decoding untimed (kind `fresh`), native view pays first access inside dispatch; outer middlewares stay | #2195 | taken in the PR, not signed off separately |
| B-14 | `py.detach` deferred to the first `#[pyfunction]`; no custom `Drop` (depth cap 128); strict mode = `Options { strict: bool }` per call; unknown update types via trait const `Decode::UNKNOWN_KEYS`; unknown tag or malformed member -> `UnknownMember` (D107); hook counts bounded to 1024 keys, values cut to 64 bytes | #2086 | taken in the PR, not signed off separately |

## Void list

The gate is not passed, so no item is confirmed: every item below is **open, iteration planned**. None is
withdrawn either: the spike is not reverted and the gate-conditional plans stay `todo`, waiting for a passing re-run.
D1, D6 and D17 are not in D104's conditional set and are not affected.

| Item | What it is | Status |
|---|---|---|
| D4 | D104 conditional set | open, iteration planned |
| D11 | D104 conditional set | open, iteration planned |
| D14 | D104 conditional set (CallbackData without pydantic) | open, iteration planned |
| D53 (mechanism) | D104 conditional set | open, iteration planned |
| D83 | D104 conditional set | open, iteration planned |
| D84 | D104 conditional set | open, iteration planned |
| D85 | D104 conditional set | open, iteration planned |
| D86 | D104 conditional set | open, iteration planned |
| D87 | D104 conditional set | open, iteration planned |
| D91 | D104 conditional set | open, iteration planned |
| D92 | D104 conditional set | open, iteration planned |
| D93 | D104 conditional set | open, iteration planned |
| D94 | D104 conditional set | open, iteration planned |
| D95 | D104 conditional set | open, iteration planned |
| D102 | D104 conditional set (one-crate layout) | open, iteration planned |
| D103 | D104 conditional set (independent bound views) | open, iteration planned |
| D105 | Also dependent: unknown fields as attributes (deferred in B-05, no `__getattr__`) | open, iteration planned |
| D106 | Also dependent: cached tuples | open, iteration planned |
| D107 | Also dependent: mechanism, nearest decoded union absorbs malformed data | open, iteration planned |
| D108 | Also dependent: raw / value semantics | open, iteration planned |
| D109 | Also dependent: reserved native names (the overlay rename rule itself survives) | open, iteration planned |
| D16 | Also dependent: thin re-exports from `_core` | open, iteration planned |
| D26 | Also dependent: this gate (a redesign gets its own gate) | open, iteration planned |
| D99 | Also dependent: unknown kwargs on Rust method classes | open, iteration planned |
| D25 / D117 / PD-07 | Also dependent: lazy text on frozen Rust fields, rendered by the Rust encoder | open, iteration planned |
| D96 rationale | Also dependent: generated method classes not subclassable | open, iteration planned |
| PD-15 | Also dependent: entity kernel in Rust (reopen placement) | open, iteration planned |
| PD-30 | Also dependent: C-18 golden-diff duty | open, iteration planned |
| Research 02 section 5.1 | Mechanism: `*_ext.rs` + `.pyi` fragment workflow, Rust type / method emitters | open, iteration planned |
| Research 08 section 7 items 11-16 | Mechanism: placement rules | open, iteration planned |
| README breaking change 1 | Not pydantic, native API | open, iteration planned |
| README breaking change 2 | All immutable, D15 as realised | open, iteration planned |
| README breaking change 3 | Subclass `register` | open, iteration planned |
| README breaking change 12 | CallbackData without pydantic (D14) | open, iteration planned |
| README breaking change 18 | `model_dump_json` wire names | open, iteration planned |
| README breaking change 19 | JSON-shaped extras | open, iteration planned |
| README breaking change 22 | `as_` new view (as built: returns `self` for the view's own bot, B-07 #1) | open, iteration planned |
| README breaking change 23 | Tuples | open, iteration planned |
| Plans, Gate-conditional `yes` | C-14, C-18, C-19, C-20, C-21, C-27, D-07, D-08, D-09, D-10, D-11, D-12, D-13, D-14, D-15, D-16, D-17, E-09, F-11, F-12, G-06, G-09, H-12, H-13, H-16, H-17, H-20, I-04, I-06, I-17 (30 plans; `v4/plans/README.md:172-298`) | open, iteration planned (stay `todo`) |
| Plans, Gate-conditional `partial` | C-13, E-14 (re-plans only the gate-dependent part), E-21 (same) (3 plans; `v4/plans/README.md:171,216,223`) | open, iteration planned (stay `todo`) |
| D1 (mandatory Rust core) | Not in D104's list | not affected |
| D6 (butcher in Rust) | Not in D104's list | not affected |
| D17 (single maturin distribution) | Not in D104's list | not affected |

## Proposed decision entries

For `v4/research/README.md`, table `| # | Decision | Choice |`, after D122. D124 is recorded here before the
round-2 re-run, as `benchmarks/AGENTS.md` asks for a change to what a frozen workload measures.

| D123 | Spike gate | **Model-layer spike gate: not passed on 2026-12-27; iteration planned.** The B gate (`benchmarks/b_gate/gate.toml`) judged NO-GO: `dispatch.routing.52-handlers` fails "no slower" on every gated platform and interpreter (median of cell ratios 1.03–1.08 against 1.00); every other gated item measured validly passes (parse 5.4–9.6× against 3×, memory 4.4–5.5× against 4×, access, encode, sustained GC, semantic ids). Results, raw samples and run records: [`benchmarks/b_gate/RESULT.md`](../../benchmarks/b_gate/RESULT.md). No rollback: the spike stays, the thresholds stay frozen, and the dispatch path is worked on until a re-run passes. D104's conditional set (D4, D11, D14, D53 mechanism, D83–D87, D91–D95, D102, D103), the dependent decisions and the Gate-conditional plans stay open (plans `todo`, not `blocked`) until then; D1, D6 and D17 are not affected. Void list: RESULT.md ([19](19-review-resolutions.md) D104, [13](13-aiogram-rust-review.md)) |
| D124 | Spike gate | **Dispatch workloads: the native side's type checks take the native class first.** The tag's `Command` filter and `UserContextMiddleware`, which the B-12 dispatch workloads reach, check `isinstance(x, (native class, tag class))` on the native side (`benchmarks/b_gate/dispatch/scratch.py`, `_OWN_CLASS`), because 4.x code checks against its own class. Before, a native view passed them only through the ABC shim, at 310–600 ns per check against 21–36 ns for the 3.x side's exact-type path: 27 checks at `last` made the whole round-1 gap (RESULT.md, *Where the dispatch gap comes from*). The 3.x side, the thresholds and every other workload are unchanged. Round 1 stays recorded in `benchmarks/results/round-1/`; round 2 re-measures every gated row from the commit that made the change. |

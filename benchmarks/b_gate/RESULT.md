# B gate result (B-13)

The binding go/no-go of the model spike (D104, D121), judged by [`gate.toml`](gate.toml) as frozen by B-00. The
block between the `judge` markers is written by `python -m benchmarks judge` from the committed documents in
[`benchmarks/results/`](../results/); everything outside it is hand-written.

**Round 2 verdict: NO-GO: the gate is not passed.** Round 2 re-measured every gated row from `c2eccb5b`, which
carries D124 (`5239dbff`, *Proposed decision entries*) and its review fixes. D124 removed the round-1 dispatch gap.
`dispatch.routing.52-handlers` now runs at parity with 3.x and still fails the "no slower" rule on three of the four
gated rows. On Linux x86_64 (uvloop)
cp313 and cp314 the median of the cell ratios is 1.0007 and 1.0062 against 1.00. On macOS arm64 cp313 one cell's CI
upper bound is 1.0654 against 1.05. macOS arm64 cp314 passes. Every other gated item that was measured validly passes.
Two macOS cp313 rows stay invalid by drift (*Invalid rows*); they do not change the verdict.

The verdict is recorded as the judge gives it. The thresholds stay as frozen in `gate.toml`, and the spike stays in
place: the plan's NO-GO branch is not taken. *Why round 2 sits at the threshold* shows why a further change to the
native side is unlikely to move this row. The iteration of the dispatch path ends with this round, and the next step
is open. Round 1 is summarised under *Round 1*; its full record and documents are in
[`benchmarks/results/round-1/`](../results/round-1/).

## What failed

"No slower" (B-00): per position × FSM cell, the upper bound of the 95% bootstrap CI of native / 3.x is ≤ 1.05, and
the median of the eight cell ratios is ≤ 1.00.

| platform | interpreter | runner CPU | cells with CI upper > 1.05 | median of cell ratios | cell with the highest CI upper (ratio, CI upper) | rule |
|---|---|---|---|---|---|---|
| linux-x86_64 | cp313 | AMD EPYC 9V74 | 0 of 8 | 1.0007 | `last, fsm=on`: 1.0093 (1.0278) | fails (median) |
| linux-x86_64 | cp314 | Intel Xeon 6975P-C | 0 of 8 | 1.0062 | `last, fsm=on`: 1.0170 (1.0253) | fails (median) |
| macos-arm64 | cp313 | Apple M2 Pro | 1 of 8 | 0.9928 | `first, fsm=off`: 1.0035 (1.0654) | fails (cell) |
| macos-arm64 | cp314 | Apple M2 Pro | 0 of 8 | 0.9911 | `last, fsm=on`: 1.0071 (1.0368) | passes |

In round 1 the same rows had 5 to 7 cells above 1.05 each and medians of 1.03–1.08.

## Why round 2 sits at the threshold

- **The sides are at parity, and repeats land on both sides of 1.00.** The judge takes the first valid attempt and
  ignores later attempts of the same rows. Two such attempts exist at `c2eccb5b`, made for other rows of their
  documents:
  - Linux cp314 on an AMD EPYC 9V74 runner (the job re-run, attempt 2) gives a dispatch median of 0.9677, with every
    cell below 1.00. Attempt 1, on the Xeon 6975P-C runner, gave 1.0062.
  - macOS cp313, re-run on the same host three hours after its judged attempt, gives 1.0088 against 0.9928. The cell
    that failed reads 0.9580 (1.0089).

  The seven dispatch medians measured at this commit range from 0.968 to 1.009: four below 1.00, three above. One of
  them, 0.9926, is the macOS cp314 attempt the judge rejects for the dirty tree. The in-process measurement behind
  D124 ("own class" in *Where the dispatch gap comes from*) gave 0.986–1.0015.
- **The native side has little left to win in this row.** Both sides run the tag's 3.x Dispatcher and filters
  (B-12); only the update objects differ. At `last` the model-dependent work is small, out of about 225–260 µs per
  dispatch on Linux:
  - the attribute reads, 3.0–5.3 µs when replayed, already faster on the native side;
  - since D124, about 1 µs of type checks on either side.

  Views that cost nothing would move the ratio by about 2%, the size of the spread between repeats.
- **The failing cell's CI is wide from noise, not from cost.** The macOS cp313 cell `first, fsm=off` takes about
  19.5 µs per dispatch on both sides; its ratio is 1.0035. The native side's p95 is 24.0 µs against a median of
  19.5 µs, and that widens the CI. The host's 1-minute load stayed at 1.8–2.2 while the dispatch cells ran.
- **The 4.x dispatch path is not in this row.** These parts run only in this tree's own Dispatcher, not in the tag's
  Dispatcher that this row measures on both sides (with `rejectors = false`):
  - the compiled routing table (E-02) and the routing snapshot (E-03);
  - sync filters (E-07) and compiled magic filters (E-08);
  - the Rust `routing_keys()` with compiled rejectors (E-09).

  Their thresholds are E-21's. E-09 itself is gate-conditional on this gate.
- **The median rule has no allowance for run-to-run spread.** With the sides at parity, a row's median falls on
  either side of 1.00 from one run to the next, and the rule needs all four rows below it.

## Options for the noise question

Decision (2026-12-28): how the "no slower" rule treats measurement noise is decided separately, and until then the
thresholds in `gate.toml` stay as frozen. This section lays out four options and picks none. Each has a draft entry
under *Proposed decision entries* (D125, A–D).

### How the figures were computed, and why they are not a verdict

The figures re-judge the committed documents offline, without new runs:
- Ratios and per-cell CI upper bounds are the ones the judge reads: head median / base median, and 1 + `ci95[1]`.
- Each attempt's validity comes from the judge run on that document alone.
- Option B's bootstrap resamples the same way as the harness's `bootstrap_ci` (10,000 resamples, seed 0).
- The two encode workloads under the same rule (one cell each, ratios 0.03–0.06) pass under every option; C leaves
  them on the first valid attempt.

These figures are not a verdict:
- Options A–C change `gate.toml`, which is one of the judge's measured trees.
- Every row records its workload's threshold, so after a threshold change the judge rejects every committed row of
  that workload: "gate fields differ from gate.toml".
- `benchmarks/AGENTS.md` asks for such a decision before a re-run. A verdict under A–C therefore comes from a round 3
  measured after the decision, with every gated row re-measured from the new commit: about 4 h on GitHub and 3.5 h on
  the quiet Mac, as in round 2.

### The options

| option | rule for a no-slower workload | change | cost besides round 3 | reversible |
|---|---|---|---|---|
| **A**: allowance on the median | median of the cell ratios ≤ 1.02; every cell's CI upper bound ≤ 1.05, as now | one `gate.toml` value (`median_max`) | none | yes, by a decision before a later re-run |
| **B**: one pooled bound | the 95% bootstrap CI upper bound of the geometric mean of the cell ratios ≤ 1.02, and no cell's CI upper bound above 1.10 (so the mean cannot hide one slow cell) | a new rule in the judge (with tests) and in `gate.toml` | the judge change | yes, as A |
| **C**: three attempts, combined | for `dispatch.routing.52-handlers` only (the encode rows keep the first valid attempt), three valid attempts per platform × interpreter instead of the first; the median of the three row medians ≤ 1.00, and per cell the median of the three CI upper bounds ≤ 1.05 | the judge's attempt rule for this workload; the attempt count in `gate.toml` | the judge change, and two more dispatch-only compares per row and round (each a few minutes on the Mac, one short job on a fresh runner VM on Linux) | yes, as A |
| **D**: as is | median ≤ 1.00, every cell's CI upper bound ≤ 1.05 | none | none | — |

### What each option does to the committed rows

Judged attempts, the first valid one per row:

| option | round 1 | round 2 | Linux A/A probe (3 VMs) |
|---|---|---|---|
| D (current rule) | fails 4 of 4 | fails 3 of 4: medians 1.0007 and 1.0062, the macOS cp313 cell at 1.0654 | passes 3 of 3 (medians 0.970–1.000) |
| A | fails 4 of 4 (medians 1.031–1.081) | fails 1 of 4: the macOS cp313 cell at 1.0654 | passes 3 of 3 |
| B | fails 4 of 4 (pooled upper bounds 1.029–1.079) | passes 4 of 4 (pooled upper bounds 0.998–1.005; largest cell CI upper 1.065) | passes 3 of 3 (0.977–1.005) |
| C | fails on Linux: cp313's three valid attempts read 1.061, 1.081 and 1.101; cp314's two read 1.031 and 1.045, so a third cannot bring the median to 1.00. macOS: open, one valid attempt per row (1.050, 1.056) | open: 1–2 valid attempts per row are committed | not applicable |

- **A.** Adding a cell allowance as well (CI upper bound ≤ 1.07) would also pass the macOS cp313 cell. Round 1 would
  still fail on its medians.
- **B.** The round-2 pooled upper bounds per row are 1.0009 (Linux cp313), 1.0045 (Linux cp314), 1.0031 (macOS cp313)
  and 0.9976 (macOS cp314). A bound of 1.03 would let round 1's Linux cp314 row through (1.029); 1.02 fails every
  round-1 row.
- **C.** Round 2's valid attempts are listed below. For Linux cp314 and macOS cp313, a third attempt at or below 1.00
  decides the row; Linux cp313 and macOS cp314 need two more.

  | row | valid attempts (median of the cell ratios) |
  |---|---|
  | Linux cp313 | 1.0007 |
  | Linux cp314 | 1.0062, 0.9677 |
  | macOS cp313 | 0.9928, 1.0088 |
  | macOS cp314 | 0.9911 (its other attempt is invalid) |
- **D.** Round 2's seven medians have a mean of 0.994 and a standard deviation of 0.014. At that spread, a row's median
  lands at or below 1.00 about two times in three, and all four rows do in about one round in five, before the cell
  rule. This is a rough figure: it treats the rows as independent.
- **Every option.** Even with the dispatch row passing (B), round 2's verdict would be INCOMPLETE, not GO: macOS cp313
  `access.warm.update.realistic` and `remount.flat` are invalid by drift, with one attempt left.

### No allowance is fair if

- **The repeats lean above 1.00.** At `c2eccb5b`, three of seven medians are above 1.00 and their mean is 0.994. If
  most repeats of a commit read above 1.00, the rule is catching a real slowdown that an allowance would hide.
- **The noise can be cut below the margin.** With a true ratio near 0.994, a median at or below 1.00 becomes reliable
  when the spread of a row's median falls to about 0.002. If the spread shrinks with the square root of the sample
  count, that takes about 45 times the samples per cell: some 300 per side, against 7. It also needs the runner VM
  effect gone: the Linux A/A probe of identical code alone spans 0.970–1.000.
- **The row is a product promise rather than a measurement.** The promise would be that a 3.x bot running on views is
  never slower, by any margin, on any runner. If so, the rule says exactly that, and the native side has to become
  measurably faster in this row. Its model-dependent share is about 2% of a dispatch (*Why round 2 sits at the
  threshold*).

## Invalid rows

| platform | interpreter | item | attempts |
|---|---|---|---|
| macos-arm64 | cp313 | `access.warm.update.realistic` | drift −16.8%, −19.6% |
| macos-arm64 | cp313 | `remount.flat` | with the row above |

Drift means the 3.x side of the compare is more than 10% off the frozen baseline
(`b-gate-baseline-macos-arm64-cp313.json`, 2026-12-26). Both attempts are faster than the baseline by a similar amount,
so a third attempt was not run. In round 1 the row was valid (0.48 against 1.6).

Two other attempts were invalid; each was followed by a valid one:
- **Linux cp314 timing, attempt 1.** `access.first.update.realistic` drifted +10.9%, and `remount.flat` fell with it.
  The job re-run (attempt 2) is valid.
- **macOS cp314, attempt 1: `head tree dirty`.** A judge run without `--result` rewrote `RESULT.md`, which is not a
  measured file, while the compare ran. The judge rejects the whole document; attempt 2 is the judged one.

## Round 1

Round 1 measured `78ef6a5d` and the later commits with the same measured trees; its documents are in
`benchmarks/results/round-1/`. It judged NO-GO, with `dispatch.routing.52-handlers` failing on every gated row:

| platform | interpreter | cells with CI upper > 1.05 | median of cell ratios | worst cell (ratio, CI upper) |
|---|---|---|---|---|
| linux-x86_64 | cp313 | 7 of 8 | 1.0814 | `unhandled, fsm=off`: 1.0889 (1.0956) |
| linux-x86_64 | cp314 | 5 of 8 | 1.0308 | `unhandled, fsm=off`: 1.0674 (1.0842) |
| macos-arm64 | cp313 | 6 of 8 | 1.0498 | `unhandled, fsm=off`: 1.0714 (1.1049) |
| macos-arm64 | cp314 | 6 of 8 | 1.0564 | `unhandled, fsm=on`: 1.1020 (1.1125) |

The extra cost grew with the number of handlers passed before a match, about +0.2–0.3 µs per handler on cp313. Five
Linux first-access rows stayed invalid by drift after three attempts. The full round-1 text is in
[`round-1/RESULT.md`](../results/round-1/RESULT.md): invalid rows, deviations, and the informational runs (cp311,
cp314t, cp315, linux-arm64).

## Where the dispatch gap comes from

This is the round-1 attribution, measured before D124; it led to D124.

`benchmarks/b_gate/attribution.py` (informational, never judged) runs both sides of `dispatch.routing.52-handlers` in
one process through the same tag dispatcher, with the native side set up as the gate's (the tag as `aiogram_tag`, the
ABC shims). It does three things:
- times every cell as the gate's `fresh` kind, with the sides interleaved;
- times every cell again with one change made in memory on both sides;
- counts the attribute reads and `__instancecheck__` calls of one dispatch, and replays those reads on fresh updates.

macOS ran on the quiet host. Linux x86_64 ran in GitHub run 52173790120, one VM per interpreter: EPYC 9V74 for cp313,
Xeon 8370C for cp314. The in-process gap matches the judged one on macOS (median 1.049 / 1.051 against
1.050 / 1.056). On Linux it lands within ±0.03 of it (1.052 / 1.064 against 1.081 / 1.031), the spread between runner
VMs seen before. The documents are in `benchmarks/results/attribution/`.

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
  per update). It also adds the 26 `__class__` reads those calls make. Each check costs 310–600 ns, against 21–36 ns
  for a pydantic object's exact-type check. Checking the native class first ("own class", what a 4.x filter runs) has
  this effect:
  - it removes the whole `last, fsm=on` gap on macOS and Linux cp313, and all but 1.5 µs on Linux cp314;
  - the median of the cell ratios drops to 0.986–0.993, and to 1.0015 on Linux cp314.
- **A faster shim is not enough.** Memoising the ABC answer per type still costs a Python call per check: the median
  stays at 1.010–1.015.
- **The getters are not the cost.** Replaying every read of a `last` dispatch on fresh updates, first access included,
  is faster on the native side: 2.96 against 3.68 µs on macOS cp313, 4.40 against 5.34 µs on Linux cp313. Dropping
  the matched handler's own reads (`text`, `from_user.id`, `chat.id`, the first entity) moves the gap by 0.6–3 µs.
  That is within the run-to-run spread on macOS. On Linux cp314 it reaches 3 µs, from the first access of the nested
  objects.
- **What is left on Linux cp314** after the own-class check (+1.5 µs at `last`): the `UserContextMiddleware` check and
  the first access of the handler's nested objects.

## How it was run

| | Linux x86_64 (gated) | macOS arm64 (gated) |
|---|---|---|
| Host | GitHub Actions `ubuntu-latest`, 4 vCPU, 16 GB; round 2 runners: AMD EPYC 7763 / 9V74, Intel Xeon 6975P-C | Apple M2 Pro (6P + 4E), 32 GB, macOS 27.0.1, AC power, Low Power Mode off |
| Loop | uvloop 0.23.0 | `auto` (uvloop 0.23.0) |
| Interpreters | CPython 3.13.x, 3.14.x (uv) | CPython 3.13.7, 3.14.2 (uv) |
| Build | release, thin LTO, pyo3 0.30.1, `alloc-stats` | same |
| 3.x side | `v4-baseline/3.x-optimised` (`e3795187`) | same |
| Frozen baseline | one per runner VM and case group, recorded on it right before its compare | `b-gate-baseline-macos-arm64-cp313.json`, `…-cp314.json` (B-13, AC power) |

- **Judge.** `benchmarks/judge.py` at `055bc9f6`, unchanged since round 1 (its history is in round 1's file).
- **Measured code.** Every round-2 gated document measures the git trees of the judge's `SOURCES` at `c2eccb5b`.
  Linux: GitHub run 52184469331 (`gate=gated`), with its cp314 timing job re-run once (attempt 2). macOS: the
  quiet host, from the same commit.
- **Semantic ids.** cp311 and cp314t (`PYTHON_GIL=0`) on both gated platforms.
- **Each gated compare.** `compare --base v4-baseline/3.x-optimised --head WORKTREE --cases <gate or a group>`,
  median of 7, GC off, interleaved, warm-up of 20 round-trips.

### Deviations from the plan

- **Linux x86_64 hosts.** The plan names the A-05 reference hosts, and none exists for Linux x86_64. The gated Linux
  runs use GitHub Actions `ubuntu-latest` runners. Each case group gets one VM, which records its own frozen 3.x
  baseline of that group and then runs the compare, so the drift check compares two runs on the same machine. A runner
  is a shared VM, so the tag-vs-tag A/A probe below was run first.
- **`compare` + `judge` instead of `run` + `report`.** `compare` measures both sides interleaved in one session
  (the protocol's A/B rule); `judge` applies `gate.toml` (see `benchmarks/README.md`, *Judge*).
- **Attempts.** The first valid attempt per platform × interpreter × workload is final. An invalid attempt (drift,
  protocol, tree) is kept and listed in the judge block, and three invalid attempts stop a cell. Every attempt is
  committed, including the ones after a final result.
- **Rounds.** D124 changed a measured tree. The round-1 documents moved to `benchmarks/results/round-1/` (`git mv`,
  bytes unchanged) together with round 1's `RESULT.md`. The judge reads the top level only, so round 2 starts with a
  fresh reference commit and fresh attempts. The frozen macOS baselines stay at the top level and serve both rounds.
- **Semantic results** are `semantic --out` JSON documents (outcome per test id plus the environment), not JUnit files.
- **`--rss-jobs`.** RSS samples start in batches (2 for `memory.retained.child`, 4 for the smaller children) so a
  3.x sample of about 4 GB fits the runner's 16 GB.
- **macOS baselines re-recorded** (round 1). The B-02 file named `…-cp314.json` holds a free-threaded 3.14 run; it is
  now `…-cp314t.json` (bytes unchanged). B-13 first recorded a GIL cp314 baseline and a cp313 dispatch supplement.
  It then found that they and the B-02 cp313 file were recorded fully or partly on battery, where this Mac runs with
  Low Power Mode on and every timing is about 1.45× slower. Its AC compares drifted about −30% from them. Both gated
  baselines were recorded again on AC power. The replaced files are in `benchmarks/results/superseded/`, bytes
  unchanged, and the judge does not read them.
- **Pauses** (round 2). The macOS host switched to battery once, during the first cp313 compare. The run was stopped
  without a document and run again from the start on AC power.
- **macOS cost, recorded twice.** The first macOS cost record was taken while `RESULT.md` was modified, as with the
  cp314 compare. It was recorded again on a clean tree (`…-cost-2.json`). The first record is in
  `benchmarks/results/superseded/`, bytes unchanged: the judge lists cost records without checking the tree.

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

## Build cost

Round 2 re-measured only the gated rows, the semantic ids and the build cost. Round 1's informational runs are in its
file.

Cost (`benchmarks/b_gate/cost.py`, last tables of the judge block): `b-gate-2026-12-27-linux-x86_64-cp313-cost-52184469331-1.json` reads 16 codegen units of 4.75 MB in total, the largest 436 kB; `b-gate-2026-12-28-macos-arm64-cp313-cost-2.json` reads 16 codegen units of 3.28 MB in total, the largest 320 kB. The "_core import footprint" includes
the Python modules the extension loads at init (the `aiogram` package and pydantic, about 1,100 modules), not the
extension alone.

<!-- judge:begin -->
<!-- generated by `python -m benchmarks judge`; edit outside the markers -->

**Verdict: NO-GO** (119 pass, 3 fail, 2 invalid or incomplete, of 124 gated items). Judge: `055bc9f6`.

### Gated items

| platform | interp. | item | rule | value | 3.x median (p5..p95) | native median (p5..p95) | unit | memory (3.x / native) | status | source |
|---|---|---|---|---|---|---|---|---|---|---|
| linux-x86_64 | cp313 | `parse.update.realistic` | speedup >= 3.0 | 6.1207 | 77.383 (75.798..77.649) | 12.643 (12.635..12.710) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `parse.update.text.small` | speedup >= 3.0 | 6.5594 | 15.641 (15.398..16.080) | 2.384 (2.374..2.432) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 6.3716 | 5,739.230 (5,704.939..5,939.815) | 900.747 (899.319..908.162) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `parse.response.sendMessage` | speedup >= 3.0 | 8.0090 | 14.687 (14.603..14.746) | 1.834 (1.828..1.839) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `access.first.update.realistic` | slowdown <= 2.0 | 0.6507 | 2.851 (2.822..2.920) | 1.855 (1.790..1.886) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `access.first.update.text.small` | slowdown <= 2.0 | 1.0022 | 1.133 (1.116..1.157) | 1.136 (1.117..1.163) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.4029 | 2.819 (2.802..2.860) | 1.136 (1.100..1.266) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.6992 | 1.174 (1.131..1.180) | 0.821 (0.775..0.922) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `memory.retained.untouched` | speedup >= 4.0 | 5.0480 | 41,584 (41,579..41,585) | 8,238 (8,235..8,238) | B | tracemalloc 40,270 / tracemalloc 859, alloc_stats 6,430 | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json |
| linux-x86_64 | cp313 | `memory.retained.typical-access` | speedup >= 4.0 | 4.3894 | 41,585 (41,582..41,586) | 9,474 (9,473..9,475) | B | tracemalloc 40,270 / tracemalloc 1,857, alloc_stats 6,542 | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json |
| linux-x86_64 | cp313 | `memory.retained.child` | speedup >= 4.0 | 4.7207 | 41,000 (40,925..41,102) | 8,685 (8,682..8,689) | B | tracemalloc 103,064 / tracemalloc 272, alloc_stats 6,494 | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-child-52184469331-1.json |
| linux-x86_64 | cp313 | `memory.sustained-gc` | growth <= 0.05 | 0.0000 | 98.136 (96.988..98.812) | 14.758 (14.719..14.801) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9885 | 34.704 (34.393..35.127) | 34.091 (33.953..34.287) | us |  | **pass**: ratio 0.9823 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9879 | 26.790 (26.691..26.999) | 26.354 (26.303..26.436) | us |  | **pass**: ratio 0.9837 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0112 | 156.284 (154.801..157.050) | 156.900 (155.321..157.940) | us |  | **pass**: ratio 1.0039 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0025 | 136.471 (136.017..137.279) | 135.745 (135.029..136.940) | us |  | **pass**: ratio 0.9947 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0278 | 258.785 (257.771..261.730) | 261.182 (259.674..274.465) | us |  | **pass**: ratio 1.0093 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0053 | 228.181 (225.840..229.456) | 227.585 (225.323..227.933) | us |  | **pass**: ratio 0.9974 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0101 | 252.360 (250.707..254.500) | 253.678 (251.642..254.202) | us |  | **pass**: ratio 1.0052 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0143 | 219.339 (218.917..221.521) | 220.975 (219.494..222.942) | us |  | **pass**: ratio 1.0075 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0007 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| linux-x86_64 | cp313 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0614 | 9.814 (9.782..9.879) | 0.597 (0.591..0.607) | us |  | **pass**: ratio 0.0608 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0608 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp313 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0373 | 18.418 (18.254..18.715) | 0.680 (0.677..0.690) | us |  | **pass**: ratio 0.0369 | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp313 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0369 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp313 | `remount.flat` | native-flat <= 1.25 | 0.9977 | 0.177 (0.177..0.183) | 0.177 (0.176..0.178) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `parse.update.realistic` | speedup >= 3.0 | 5.6784 | 67.470 (67.420..67.625) | 11.882 (11.839..11.913) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `parse.update.text.small` | speedup >= 3.0 | 6.5038 | 14.008 (13.976..14.020) | 2.154 (2.143..2.164) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 6.1468 | 5,128.123 (5,101.513..5,132.840) | 834.274 (833.222..837.696) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `parse.response.sendMessage` | speedup >= 3.0 | 8.2888 | 14.005 (13.939..14.138) | 1.690 (1.685..1.691) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `access.first.update.realistic` | slowdown <= 2.0 | 0.5067 | 3.701 (3.674..3.717) | 1.875 (1.845..1.922) | us |  | **pass** | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json |
| linux-x86_64 | cp314 | `access.first.update.text.small` | slowdown <= 2.0 | 0.7299 | 0.998 (0.981..1.026) | 0.728 (0.724..0.730) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.3276 | 2.745 (2.625..2.801) | 0.899 (0.888..0.910) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.5509 | 1.018 (0.978..1.055) | 0.561 (0.559..0.565) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `memory.retained.untouched` | speedup >= 4.0 | 5.1055 | 42,050 (42,048..42,051) | 8,236 (8,235..8,239) | B | tracemalloc 41,054 / tracemalloc 875, alloc_stats 6,430 | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json |
| linux-x86_64 | cp314 | `memory.retained.typical-access` | speedup >= 4.0 | 4.4382 | 42,049 (42,048..42,052) | 9,474 (9,473..9,475) | B | tracemalloc 41,118 / tracemalloc 2,009, alloc_stats 6,542 | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json |
| linux-x86_64 | cp314 | `memory.retained.child` | speedup >= 4.0 | 4.7844 | 41,555 (41,417..41,567) | 8,685 (8,676..8,692) | B | tracemalloc 107,641 / tracemalloc 352, alloc_stats 6,494 | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-child-52184469331-1.json |
| linux-x86_64 | cp314 | `memory.sustained-gc` | growth <= 0.05 | 0.0000 | 66.332 (66.199..66.701) | 12.034 (12.015..12.088) | us |  | **pass** | b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0215 | 39.844 (39.796..40.122) | 40.066 (39.974..40.998) | us |  | **pass**: ratio 1.0056 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9714 | 28.795 (28.676..29.071) | 27.933 (27.814..28.097) | us |  | **pass**: ratio 0.9701 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0096 | 158.349 (157.948..159.273) | 159.396 (158.953..159.821) | us |  | **pass**: ratio 1.0066 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9946 | 138.571 (137.571..139.804) | 136.975 (136.646..137.734) | us |  | **pass**: ratio 0.9885 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0253 | 255.009 (252.069..256.226) | 259.343 (256.246..259.854) | us |  | **pass**: ratio 1.0170 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0095 | 223.365 (222.006..225.478) | 224.672 (223.574..225.350) | us |  | **pass**: ratio 1.0059 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0181 | 243.741 (242.668..245.609) | 246.756 (245.978..248.291) | us |  | **pass**: ratio 1.0124 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0143 | 211.744 (211.085..214.006) | 214.093 (213.739..214.700) | us |  | **pass**: ratio 1.0111 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 1.0062 |  |  |  |  | **fail**: median of 8 cell ratio(s) |  |
| linux-x86_64 | cp314 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0524 | 9.052 (9.015..9.093) | 0.473 (0.472..0.475) | us |  | **pass**: ratio 0.0523 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0523 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp314 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0343 | 16.385 (16.322..16.499) | 0.561 (0.560..0.563) | us |  | **pass**: ratio 0.0342 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json |
| linux-x86_64 | cp314 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0342 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| linux-x86_64 | cp314 | `remount.flat` | native-flat <= 1.25 | 1.0389 | 0.169 (0.169..0.169) | 0.176 (0.175..0.176) | us |  | **pass** | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json |
| macos-arm64 | cp313 | `parse.update.realistic` | speedup >= 3.0 | 6.5586 | 52.787 (52.614..54.339) | 8.049 (8.028..8.117) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.update.text.small` | speedup >= 3.0 | 7.4735 | 11.681 (11.592..12.233) | 1.563 (1.559..1.628) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 7.0583 | 3,715.011 (3,704.155..3,744.624) | 526.331 (517.426..532.240) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `parse.response.sendMessage` | speedup >= 3.0 | 9.1969 | 11.211 (11.068..11.744) | 1.219 (1.192..1.252) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.first.update.realistic` | slowdown <= 2.0 | 0.7758 | 1.417 (1.372..1.473) | 1.099 (1.057..1.124) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.first.update.text.small` | slowdown <= 2.0 | 1.0765 | 0.610 (0.600..0.635) | 0.657 (0.655..0.660) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `access.warm.update.realistic` | slowdown <= 1.6 |  |  |  |  |  | **invalid**: 2 invalid attempt(s) |  |
| macos-arm64 | cp313 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.8458 | 0.626 (0.605..0.637) | 0.530 (0.527..0.538) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.untouched` | speedup >= 4.0 | 5.2030 | 43,374 (43,373..43,377) | 8,336 (8,332..8,340) | B | tracemalloc 40,270 / tracemalloc 859, alloc_stats 6,430 | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.typical-access` | speedup >= 4.0 | 4.5376 | 43,376 (43,372..43,378) | 9,559 (9,556..9,560) | B | tracemalloc 40,270 / tracemalloc 1,857, alloc_stats 6,542 | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.retained.child` | speedup >= 4.0 | 5.4839 | 41,930 (41,922..41,932) | 7,646 (7,643..7,652) | B | tracemalloc 102,938 / tracemalloc 272, alloc_stats 6,494 | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `memory.sustained-gc` | growth <= 0.05 | 0.0002 | 54.589 (54.486..54.901) | 8.251 (8.232..8.291) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9951 | 25.189 (25.167..25.799) | 24.967 (24.863..25.708) | us |  | **pass**: ratio 0.9912 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0654 | 19.455 (19.154..20.678) | 19.524 (18.889..24.005) | us |  | **fail**: ratio 1.0035 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9937 | 107.248 (106.956..107.952) | 106.249 (105.657..108.890) | us |  | **pass**: ratio 0.9907 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0168 | 92.157 (91.819..95.198) | 91.646 (91.383..93.697) | us |  | **pass**: ratio 0.9945 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9840 | 176.085 (174.826..177.908) | 172.604 (171.991..172.929) | us |  | **pass**: ratio 0.9802 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0200 | 152.163 (151.537..156.762) | 151.495 (150.972..157.296) | us |  | **pass**: ratio 0.9956 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9903 | 169.691 (169.354..170.811) | 167.313 (167.071..168.047) | us |  | **pass**: ratio 0.9860 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0281 | 147.121 (146.871..150.950) | 147.251 (146.915..151.895) | us |  | **pass**: ratio 1.0009 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 0.9928 |  |  |  |  | **pass**: median of 8 cell ratio(s) |  |
| macos-arm64 | cp313 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0638 | 7.583 (7.556..7.830) | 0.481 (0.481..0.486) | us |  | **pass**: ratio 0.0635 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0635 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp313 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0417 | 14.060 (13.860..14.380) | 0.571 (0.570..0.586) | us |  | **pass**: ratio 0.0406 | b-gate-2026-12-28-macos-arm64-cp313.json |
| macos-arm64 | cp313 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0406 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp313 | `remount.flat` | native-flat <= 1.25 |  |  |  |  |  | **invalid**: 2 invalid attempt(s) |  |
| macos-arm64 | cp314 | `parse.update.realistic` | speedup >= 3.0 | 6.9241 | 55.999 (55.862..56.395) | 8.088 (8.055..8.500) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `parse.update.text.small` | speedup >= 3.0 | 7.2844 | 11.957 (11.782..12.430) | 1.641 (1.579..1.683) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `parse.response.getUpdates.100.spike` | speedup >= 3.0 | 7.5636 | 3,979.725 (3,949.972..4,018.576) | 526.166 (525.042..528.121) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `parse.response.sendMessage` | speedup >= 3.0 | 9.4356 | 11.542 (11.412..11.978) | 1.223 (1.205..1.269) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `access.first.update.realistic` | slowdown <= 2.0 | 0.7193 | 1.581 (1.571..1.611) | 1.138 (1.136..1.149) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `access.first.update.text.small` | slowdown <= 2.0 | 0.9261 | 0.774 (0.759..0.834) | 0.717 (0.716..0.741) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `access.warm.update.realistic` | slowdown <= 1.6 | 0.5030 | 1.557 (1.505..1.572) | 0.783 (0.781..0.803) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `access.warm.update.text.small` | slowdown <= 1.6 | 0.7342 | 0.772 (0.759..0.805) | 0.567 (0.564..0.570) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `memory.retained.untouched` | speedup >= 4.0 | 5.2596 | 43,839 (43,834..43,846) | 8,335 (8,333..8,343) | B | tracemalloc 41,022 / tracemalloc 875, alloc_stats 6,430 | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `memory.retained.typical-access` | speedup >= 4.0 | 4.5851 | 43,839 (43,838..43,845) | 9,561 (9,558..9,564) | B | tracemalloc 41,118 / tracemalloc 2,009, alloc_stats 6,542 | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `memory.retained.child` | speedup >= 4.0 | 5.5435 | 42,378 (42,374..42,381) | 7,645 (7,644..7,646) | B | tracemalloc 107,411 / tracemalloc 352, alloc_stats 6,494 | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `memory.sustained-gc` | growth <= 0.05 | 0.0002 | 57.963 (57.805..58.269) | 8.325 (8.309..8.361) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9735 | 28.185 (28.125..28.387) | 27.390 (27.366..27.508) | us |  | **pass**: ratio 0.9718 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=first,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9868 | 21.868 (21.833..23.462) | 21.002 (20.828..21.705) | us |  | **pass**: ratio 0.9604 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=on]` | no-slower cell CI upper <= 1.05 | 0.9938 | 117.008 (116.798..119.510) | 116.026 (115.824..116.212) | us |  | **pass**: ratio 0.9916 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=mid,fsm=off]` | no-slower cell CI upper <= 1.05 | 0.9927 | 102.731 (102.586..103.244) | 101.761 (101.527..102.097) | us |  | **pass**: ratio 0.9906 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0368 | 190.041 (189.522..198.672) | 191.388 (190.876..201.979) | us |  | **pass**: ratio 1.0071 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=last,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0364 | 172.407 (168.288..194.370) | 174.227 (168.771..179.379) | us |  | **pass**: ratio 1.0106 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | no-slower cell CI upper <= 1.05 | 1.0088 | 184.354 (184.016..184.765) | 185.111 (184.767..186.220) | us |  | **pass**: ratio 1.0041 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | no-slower cell CI upper <= 1.05 | 1.0259 | 166.208 (164.525..169.075) | 164.276 (163.459..170.126) | us |  | **pass**: ratio 0.9884 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `dispatch.routing.52-handlers` | no-slower median <= 1.0 | 0.9911 |  |  |  |  | **pass**: median of 8 cell ratio(s) |  |
| macos-arm64 | cp314 | `encode.request.sendMessage.plain` | no-slower cell CI upper <= 1.05 | 0.0641 | 7.813 (7.765..8.112) | 0.487 (0.486..0.501) | us |  | **pass**: ratio 0.0624 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `encode.request.sendMessage.plain` | no-slower median <= 1.0 | 0.0624 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp314 | `encode.request.sendMessage.defaults` | no-slower cell CI upper <= 1.05 | 0.0397 | 14.452 (14.401..14.587) | 0.573 (0.570..0.573) | us |  | **pass**: ratio 0.0396 | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| macos-arm64 | cp314 | `encode.request.sendMessage.defaults` | no-slower median <= 1.0 | 0.0396 |  |  |  |  | **pass**: median of 1 cell ratio(s) |  |
| macos-arm64 | cp314 | `remount.flat` | native-flat <= 1.25 | 0.9769 | 0.146 (0.144..0.147) | 0.143 (0.143..0.143) | us |  | **pass** | b-gate-2026-12-28-macos-arm64-cp314-2.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_concurrent_first_access_returns_one_wrapper` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_cache.py::test_reentrant_materialisation_does_not_deadlock` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_gc.py::test_cycles_through_bot_and_session_are_collectable` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_lifetime_teardown.py::test_interpreter_teardown_with_live_views` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp314t-semantic.json |
| linux-x86_64 | cp311 | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json |
| linux-x86_64 | cp314t | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json |
| macos-arm64 | cp311 | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp311-semantic.json |
| macos-arm64 | cp314t | `tests/test_core/test_bound_views.py::test_two_bots_cannot_redirect_each_others_shortcuts` | semantic passed |  |  |  |  |  | **pass**: passed | b-gate-2026-12-28-macos-arm64-cp314t-semantic.json |

### Attempts not used

| item | platform | interp. | file | why |
|---|---|---|---|---|
| `parse.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `parse.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `access.first.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | invalid: drift +10.9% |
| `access.first.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `access.warm.update.realistic` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `access.warm.update.text.small` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | linux-x86_64 | cp314 | b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | ignored: after a valid attempt |
| `remount.flat` | linux-x86_64 | cp314 | b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | invalid: no valid drift-checked row in its document |
| `parse.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `parse.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `parse.response.getUpdates.100.spike` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `parse.response.sendMessage` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `access.first.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `access.first.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `access.warm.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313.json | invalid: drift -16.8% |
| `access.warm.update.realistic` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | invalid: drift -19.6% |
| `access.warm.update.text.small` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `memory.retained.untouched` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `memory.retained.typical-access` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `memory.retained.child` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `memory.sustained-gc` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `encode.request.sendMessage.plain` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `encode.request.sendMessage.defaults` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | ignored: after a valid attempt |
| `remount.flat` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313.json | invalid: no valid drift-checked row in its document |
| `remount.flat` | macos-arm64 | cp313 | b-gate-2026-12-28-macos-arm64-cp313-2.json | invalid: no valid drift-checked row in its document |
| `parse.update.realistic` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `parse.update.text.small` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `parse.response.getUpdates.100.spike` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `parse.response.sendMessage` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `access.first.update.realistic` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `access.first.update.text.small` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `access.warm.update.realistic` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `access.warm.update.text.small` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `memory.retained.untouched` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `memory.retained.typical-access` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `memory.retained.child` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `memory.sustained-gc` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=first,fsm=on]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=first,fsm=off]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=mid,fsm=on]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=mid,fsm=off]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=last,fsm=on]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=last,fsm=off]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=unhandled,fsm=on]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `dispatch.routing.52-handlers[position=unhandled,fsm=off]` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `encode.request.sendMessage.plain` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `encode.request.sendMessage.defaults` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |
| `remount.flat` | macos-arm64 | cp314 | b-gate-2026-12-28-macos-arm64-cp314.json | invalid: head tree dirty |

### Run records

| file | kind | platform | interp. | created | CPU | load (start / end) |
|---|---|---|---|---|---|---|
| b-gate-baseline-macos-arm64-cp314t.json | frozen | macos-arm64 | cp314t | 2026-11-29T01:57:25+00:00 | Apple M2 Pro |  /  |
| b-gate-baseline-linux-arm64-cp313.json | frozen | linux-arm64 | cp313 | 2026-11-29T02:58:44+00:00 | None |  /  |
| b-gate-baseline-linux-arm64-cp314.json | frozen | linux-arm64 | cp314 | 2026-11-29T04:28:40+00:00 | None |  /  |
| b-gate-baseline-macos-arm64-cp313.json | frozen | macos-arm64 | cp313 | 2026-12-26T19:15:41+00:00 | Apple M2 Pro | [1.47, 2.3, 2.71] / [4.23, 3.97, 5.43] |
| b-gate-baseline-macos-arm64-cp314.json | frozen | macos-arm64 | cp314 | 2026-12-26T20:31:50+00:00 | Apple M2 Pro | [1.68, 2.05, 3.33] / [2.32, 2.71, 4.48] |
| b-gate-baseline-linux-x86_64-cp314-timing-52184469331-1.json | frozen | linux-x86_64 | cp314 | 2026-12-27T22:57:37+00:00 | Intel(R) Xeon(R) 6975P-C | [1.62, 0.44, 0.15] / [1.01, 0.75, 0.35] |
| b-gate-baseline-linux-x86_64-cp313-child-small-52184469331-1.json | frozen | linux-x86_64 | cp313 | 2026-12-27T22:57:41+00:00 | AMD EPYC 9V74 80-Core Processor | [2.19, 0.67, 0.23] / [2.09, 2.42, 3.2] |
| b-gate-baseline-linux-x86_64-cp313-timing-52184469331-1.json | frozen | linux-x86_64 | cp313 | 2026-12-27T22:57:42+00:00 | AMD EPYC 9V74 80-Core Processor | [2.31, 0.69, 0.24] / [1.16, 0.98, 0.47] |
| b-gate-baseline-linux-x86_64-cp314-child-small-52184469331-1.json | frozen | linux-x86_64 | cp314 | 2026-12-27T22:57:43+00:00 | AMD EPYC 7763 64-Core Processor | [2.0, 0.81, 0.33] / [1.58, 2.77, 3.48] |
| b-gate-baseline-linux-x86_64-cp313-child-52184469331-1.json | frozen | linux-x86_64 | cp313 | 2026-12-27T22:57:44+00:00 | AMD EPYC 7763 64-Core Processor | [1.85, 0.79, 0.32] / [1.22, 1.2, 1.42] |
| b-gate-baseline-linux-x86_64-cp313-memory-52184469331-1.json | frozen | linux-x86_64 | cp313 | 2026-12-27T22:57:47+00:00 | AMD EPYC 9V74 80-Core Processor | [2.36, 0.67, 0.23] / [1.25, 1.16, 1.04] |
| b-gate-baseline-linux-x86_64-cp314-child-52184469331-1.json | frozen | linux-x86_64 | cp314 | 2026-12-27T22:57:49+00:00 | Intel(R) Xeon(R) 6975P-C | [2.07, 0.69, 0.25] / [1.01, 1.1, 1.4] |
| b-gate-baseline-linux-x86_64-cp314-memory-52184469331-1.json | frozen | linux-x86_64 | cp314 | 2026-12-27T22:57:52+00:00 | Intel(R) Xeon(R) 6975P-C | [1.6, 0.51, 0.18] / [1.0, 1.0, 0.82] |
| b-gate-baseline-linux-x86_64-cp314-timing-52184469331-2.json | frozen | linux-x86_64 | cp314 | 2026-12-28T03:03:55+00:00 | AMD EPYC 9V74 80-Core Processor | [3.17, 0.94, 0.33] / [1.32, 1.08, 0.51] |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | compare | linux-x86_64 | cp314 | 2026-12-27T23:01:34+00:00 | Intel(R) Xeon(R) 6975P-C | [0.93, 0.74, 0.35] / [1.01, 0.95, 0.59] |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | compare | linux-x86_64 | cp313 | 2026-12-27T23:01:40+00:00 | AMD EPYC 9V74 80-Core Processor | [1.16, 0.98, 0.47] / [1.1, 1.07, 0.71] |
| b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json | compare | linux-x86_64 | cp314 | 2026-12-27T23:17:52+00:00 | Intel(R) Xeon(R) 6975P-C | [1.0, 1.0, 0.82] / [1.0, 1.0, 1.0] |
| b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json | compare | linux-x86_64 | cp313 | 2026-12-27T23:27:10+00:00 | AMD EPYC 9V74 80-Core Processor | [1.25, 1.16, 1.04] / [1.14, 1.14, 1.13] |
| b-gate-2026-12-27-linux-x86_64-cp314-child-52184469331-1.json | compare | linux-x86_64 | cp314 | 2026-12-27T23:48:21+00:00 | Intel(R) Xeon(R) 6975P-C | [1.01, 1.1, 1.4] / [1.0, 1.06, 1.39] |
| b-gate-2026-12-27-linux-x86_64-cp313-child-52184469331-1.json | compare | linux-x86_64 | cp313 | 2026-12-28T00:22:52+00:00 | AMD EPYC 7763 64-Core Processor | [1.22, 1.2, 1.42] / [1.25, 1.17, 1.38] |
| b-gate-2026-12-27-linux-x86_64-cp313-child-small-52184469331-1.json | compare | linux-x86_64 | cp313 | 2026-12-28T00:40:00+00:00 | AMD EPYC 9V74 80-Core Processor | [2.09, 2.42, 3.2] / [2.8, 2.66, 3.08] |
| b-gate-2026-12-27-linux-x86_64-cp314-child-small-52184469331-1.json | compare | linux-x86_64 | cp314 | 2026-12-28T00:50:11+00:00 | AMD EPYC 7763 64-Core Processor | [1.58, 2.77, 3.48] / [2.86, 2.6, 3.12] |
| b-gate-2026-12-28-macos-arm64-cp313.json | compare | macos-arm64 | cp313 | 2026-12-28T02:06:29+00:00 | Apple M2 Pro | [1.98, 2.64, 2.81] / [1.95, 2.0, 2.79] |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | compare | linux-x86_64 | cp314 | 2026-12-28T03:07:18+00:00 | AMD EPYC 9V74 80-Core Processor | [1.32, 1.08, 0.51] / [1.1, 1.12, 0.74] |
| b-gate-2026-12-28-macos-arm64-cp314.json | compare | macos-arm64 | cp314 | 2026-12-28T03:25:04+00:00 | Apple M2 Pro | [1.48, 1.85, 2.68] / [1.89, 1.84, 2.63] |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | compare | macos-arm64 | cp314 | 2026-12-28T04:50:11+00:00 | Apple M2 Pro | [1.58, 3.16, 3.19] / [3.54, 2.72, 3.09] |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | compare | macos-arm64 | cp313 | 2026-12-28T06:11:50+00:00 | Apple M2 Pro | [1.74, 2.21, 2.8] / [1.98, 2.1, 2.69] |
| b-gate-2026-12-27-linux-x86_64-cp314t-semantic-52184469331-1.json | semantic | linux-x86_64 | cp314t | 2026-12-27T22:57:52+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-27-linux-x86_64-cp311-semantic-52184469331-1.json | semantic | linux-x86_64 | cp311 | 2026-12-27T22:58:00+00:00 | AMD EPYC 7763 64-Core Processor |  /  |
| b-gate-2026-12-28-macos-arm64-cp311-semantic.json | semantic | macos-arm64 | cp311 | 2026-12-28T00:11:09+00:00 | Apple M2 Pro |  /  |
| b-gate-2026-12-28-macos-arm64-cp314t-semantic.json | semantic | macos-arm64 | cp314t | 2026-12-28T00:11:17+00:00 | Apple M2 Pro |  /  |
| b-gate-2026-12-27-linux-x86_64-cp313-cost-52184469331-1.json | cost | linux-x86_64 | cp313 | 2026-12-27T22:59:49+00:00 | Intel(R) Xeon(R) 6975P-C |  /  |
| b-gate-2026-12-28-macos-arm64-cp313-cost-2.json | cost | macos-arm64 | cp313 | 2026-12-28T09:15:25+00:00 | Apple M2 Pro |  /  |

### Informational

| file | platform | interp. | case | unit | 3.x median | native median | head / base | 95% CI of head / base |
|---|---|---|---|---|---|---|---|---|
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `parse.response.getUpdates.100` | us | 5,235.927 | 799.696 | 0.1527 | 0.1520..0.1530 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `parse.update.media.large` | us | 239.908 | 40.125 | 0.1672 | 0.1669..0.1676 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `parse.update.callback` | us | 26.475 | 4.090 | 0.1545 | 0.1539..0.1552 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `access.filter.magic` | us | 0.686 | 0.316 | 0.4606 | 0.4573..0.4631 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `serialise.to_json` | us | 38.164 | 20.701 | 0.5424 | 0.5412..0.5454 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `serialise.to_dict` | us | 39.916 | 28.270 | 0.7082 | 0.7043..0.7122 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `serialise.pickle` | us | 143.505 | 15.133 | 0.1055 | 0.1052..0.1060 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `shortcut.answer` | us | 7.635 | 0.648 | 0.0849 | 0.0843..0.0857 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `subclass.instantiate` | us | 68.160 | 11.359 | 0.1667 | 0.1664..0.1676 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 533.324 | 531.245 | 0.9961 | 0.9939..0.9984 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 450.614 | 451.958 | 1.0030 | 0.9975..1.0076 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 40.257 | 40.539 | 1.0070 | 1.0025..1.0095 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 28.770 | 28.675 | 0.9967 | 0.9911..1.0004 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 158.794 | 160.874 | 1.0131 | 1.0091..1.0192 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 135.900 | 138.376 | 1.0182 | 1.0106..1.0260 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 250.676 | 258.411 | 1.0309 | 1.0220..1.0328 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 222.729 | 227.930 | 1.0234 | 1.0120..1.0251 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 245.097 | 248.830 | 1.0152 | 1.0116..1.0228 |
| b-gate-2026-12-27-linux-x86_64-cp314-timing-52184469331-1.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 212.969 | 216.628 | 1.0172 | 1.0120..1.0221 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `parse.response.getUpdates.100` | us | 5,833.513 | 861.014 | 0.1476 | 0.1469..0.1489 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `parse.update.media.large` | us | 286.956 | 44.791 | 0.1561 | 0.1548..0.1575 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `parse.update.callback` | us | 28.233 | 4.447 | 0.1575 | 0.1554..0.1581 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `access.filter.magic` | us | 0.849 | 0.443 | 0.5219 | 0.5185..0.5255 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `serialise.to_json` | us | 54.724 | 19.889 | 0.3634 | 0.3500..0.3650 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `serialise.to_dict` | us | 53.412 | 29.444 | 0.5513 | 0.5282..0.5531 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `serialise.pickle` | us | 138.089 | 15.412 | 0.1116 | 0.1107..0.1123 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `shortcut.answer` | us | 7.694 | 0.870 | 0.1131 | 0.1125..0.1148 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `subclass.instantiate` | us | 75.875 | 11.808 | 0.1556 | 0.1553..0.1560 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 523.391 | 522.005 | 0.9974 | 0.9828..1.0063 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 445.639 | 442.292 | 0.9925 | 0.9873..0.9977 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 34.596 | 34.247 | 0.9899 | 0.9828..1.0000 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 26.819 | 26.358 | 0.9828 | 0.9788..0.9843 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 156.675 | 159.182 | 1.0160 | 1.0105..1.0186 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 135.688 | 137.893 | 1.0163 | 1.0043..1.0214 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 258.358 | 264.959 | 1.0256 | 1.0162..1.0331 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 226.280 | 230.579 | 1.0190 | 1.0121..1.0279 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 252.411 | 257.300 | 1.0194 | 1.0059..1.0327 |
| b-gate-2026-12-27-linux-x86_64-cp313-timing-52184469331-1.json | linux-x86_64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 219.061 | 223.997 | 1.0225 | 1.0053..1.0281 |
| b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json | linux-x86_64 | cp314 | `memory.retained.materialised` | B | 42,049 | 14,227 | 0.3383 | 0.3380..0.3384 |
| b-gate-2026-12-27-linux-x86_64-cp314-memory-52184469331-1.json | linux-x86_64 | cp314 | `memory.retained.raw` | B | 62,484 | 16,100 | 0.2577 | 0.2576..0.2577 |
| b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json | linux-x86_64 | cp313 | `memory.retained.materialised` | B | 41,584 | 14,167 | 0.3407 | 0.3407..0.3410 |
| b-gate-2026-12-27-linux-x86_64-cp313-memory-52184469331-1.json | linux-x86_64 | cp313 | `memory.retained.raw` | B | 62,018 | 16,101 | 0.2596 | 0.2596..0.2596 |
| b-gate-2026-12-27-linux-x86_64-cp313-child-small-52184469331-1.json | linux-x86_64 | cp313 | `memory.retained.child.chat` | B | 2,920 | 1,876 | 0.6427 | 0.6305..0.6434 |
| b-gate-2026-12-27-linux-x86_64-cp313-child-small-52184469331-1.json | linux-x86_64 | cp313 | `memory.retained.child.user` | B | 1,614 | 1,878 | 1.1634 | 1.1615..1.1648 |
| b-gate-2026-12-27-linux-x86_64-cp314-child-small-52184469331-1.json | linux-x86_64 | cp314 | `memory.retained.child.chat` | B | 3,009 | 1,877 | 0.6238 | 0.6116..0.6561 |
| b-gate-2026-12-27-linux-x86_64-cp314-child-small-52184469331-1.json | linux-x86_64 | cp314 | `memory.retained.child.user` | B | 1,629 | 1,876 | 1.1520 | 1.1493..1.1546 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.response.getUpdates.100` | us | 3,712.732 | 501.236 | 0.1350 | 0.1336..0.1361 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.media.large` | us | 187.292 | 26.909 | 0.1437 | 0.1363..0.1564 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `parse.update.callback` | us | 21.177 | 2.913 | 0.1376 | 0.1372..0.1383 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `access.filter.magic` | us | 0.585 | 0.321 | 0.5480 | 0.5404..0.5724 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.chat` | B | 2,840 | 1,269 | 0.4470 | 0.4454..0.4475 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.child.user` | B | 1,602 | 1,266 | 0.7902 | 0.7864..0.7933 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.materialised` | B | 43,374 | 14,069 | 0.3244 | 0.3243..0.3244 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `memory.retained.raw` | B | 64,549 | 16,208 | 0.2511 | 0.2510..0.2512 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 363.517 | 355.058 | 0.9767 | 0.9731..0.9804 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 306.298 | 303.805 | 0.9919 | 0.9685..1.0136 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 25.349 | 25.054 | 0.9883 | 0.9781..0.9929 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 19.381 | 19.267 | 0.9941 | 0.9633..1.0284 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 107.000 | 105.915 | 0.9899 | 0.9821..0.9963 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 92.405 | 92.001 | 0.9956 | 0.9669..1.0228 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 174.586 | 171.939 | 0.9848 | 0.9819..0.9880 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 153.372 | 152.170 | 0.9922 | 0.9759..1.0150 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 169.860 | 167.721 | 0.9874 | 0.9854..0.9930 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 147.433 | 147.547 | 1.0008 | 0.9695..1.0207 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_json` | us | 42.365 | 19.535 | 0.4611 | 0.4495..0.4733 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.to_dict` | us | 39.854 | 27.492 | 0.6898 | 0.6887..0.6938 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `serialise.pickle` | us | 99.883 | 10.192 | 0.1020 | 0.0991..0.1043 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `shortcut.answer` | us | 5.300 | 0.704 | 0.1329 | 0.1323..0.1336 |
| b-gate-2026-12-28-macos-arm64-cp313.json | macos-arm64 | cp313 | `subclass.instantiate` | us | 54.882 | 7.948 | 0.1448 | 0.1417..0.1487 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `parse.response.getUpdates.100` | us | 6,100.367 | 836.175 | 0.1371 | 0.1364..0.1377 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `parse.update.media.large` | us | 288.001 | 44.483 | 0.1545 | 0.1537..0.1596 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `parse.update.callback` | us | 28.284 | 4.578 | 0.1619 | 0.1542..0.1657 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `access.filter.magic` | us | 0.839 | 0.381 | 0.4541 | 0.4482..0.4747 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `serialise.to_json` | us | 52.201 | 20.496 | 0.3926 | 0.3921..0.3934 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `serialise.to_dict` | us | 51.611 | 29.828 | 0.5779 | 0.5759..0.5813 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `serialise.pickle` | us | 145.399 | 15.001 | 0.1032 | 0.1027..0.1041 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `shortcut.answer` | us | 7.766 | 0.838 | 0.1079 | 0.1071..0.1087 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `subclass.instantiate` | us | 74.493 | 11.565 | 0.1552 | 0.1546..0.1557 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 518.640 | 507.196 | 0.9779 | 0.9748..1.0060 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 449.110 | 438.061 | 0.9754 | 0.9716..0.9777 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 37.319 | 34.599 | 0.9271 | 0.9242..0.9337 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 30.044 | 27.195 | 0.9052 | 0.8934..0.9147 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 157.292 | 150.617 | 0.9576 | 0.9548..0.9818 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 137.341 | 132.977 | 0.9682 | 0.9660..0.9714 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 257.274 | 251.639 | 0.9781 | 0.9750..0.9824 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 228.287 | 223.376 | 0.9785 | 0.9664..0.9830 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 249.130 | 243.644 | 0.9780 | 0.9694..0.9894 |
| b-gate-2026-12-28-linux-x86_64-cp314-timing-52184469331-2.json | linux-x86_64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 220.989 | 217.495 | 0.9842 | 0.9830..0.9911 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.response.getUpdates.100` | us | 4,057.197 | 501.676 | 0.1237 | 0.1199..0.1304 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.update.media.large` | us | 205.026 | 26.731 | 0.1304 | 0.1298..0.1318 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `parse.update.callback` | us | 22.840 | 3.017 | 0.1321 | 0.1284..0.1373 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `access.filter.magic` | us | 0.671 | 0.313 | 0.4658 | 0.4643..0.4665 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.child.chat` | B | 2,855 | 1,265 | 0.4432 | 0.4414..0.4445 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.child.user` | B | 1,616 | 1,266 | 0.7835 | 0.7809..0.7853 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.materialised` | B | 43,839 | 14,116 | 0.3220 | 0.3219..0.3220 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `memory.retained.raw` | B | 65,014 | 16,207 | 0.2493 | 0.2492..0.2493 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 396.074 | 391.757 | 0.9891 | 0.9704..1.0176 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 345.341 | 339.937 | 0.9844 | 0.9686..0.9885 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 27.961 | 27.572 | 0.9861 | 0.9380..1.0157 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 21.949 | 21.522 | 0.9805 | 0.9500..1.0102 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 119.514 | 118.435 | 0.9910 | 0.9692..1.0248 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 103.221 | 101.915 | 0.9874 | 0.9796..0.9893 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 191.587 | 193.042 | 1.0076 | 0.9863..1.0214 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 170.976 | 168.887 | 0.9878 | 0.9860..0.9913 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 186.237 | 186.043 | 0.9990 | 0.9758..1.0050 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 165.540 | 164.158 | 0.9917 | 0.9649..1.0153 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.to_json` | us | 42.618 | 19.692 | 0.4620 | 0.4612..0.4717 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.to_dict` | us | 40.352 | 27.529 | 0.6822 | 0.6797..0.6868 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `serialise.pickle` | us | 104.732 | 10.249 | 0.0979 | 0.0973..0.0996 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `shortcut.answer` | us | 5.418 | 0.792 | 0.1462 | 0.1410..0.1494 |
| b-gate-2026-12-28-macos-arm64-cp314.json | macos-arm64 | cp314 | `subclass.instantiate` | us | 58.200 | 7.878 | 0.1354 | 0.1349..0.1361 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `parse.response.getUpdates.100` | us | 4,003.144 | 503.707 | 0.1258 | 0.1254..0.1266 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `parse.update.media.large` | us | 205.963 | 27.126 | 0.1317 | 0.1267..0.1367 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `parse.update.callback` | us | 22.509 | 2.903 | 0.1290 | 0.1286..0.1294 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `access.filter.magic` | us | 0.676 | 0.312 | 0.4616 | 0.4512..0.4749 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `memory.retained.child.chat` | B | 2,852 | 1,265 | 0.4434 | 0.4433..0.4455 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `memory.retained.child.user` | B | 1,617 | 1,264 | 0.7819 | 0.7778..0.7847 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `memory.retained.materialised` | B | 43,839 | 14,117 | 0.3220 | 0.3219..0.3221 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `memory.retained.raw` | B | 65,015 | 16,208 | 0.2493 | 0.2493..0.2494 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 396.189 | 392.210 | 0.9900 | 0.9868..0.9971 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 342.963 | 338.412 | 0.9867 | 0.9752..0.9982 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 28.211 | 27.560 | 0.9769 | 0.9580..1.0213 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 21.910 | 21.283 | 0.9714 | 0.9672..0.9749 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 117.210 | 116.878 | 0.9972 | 0.9906..1.0045 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 102.459 | 101.943 | 0.9950 | 0.9572..1.0282 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 191.316 | 191.587 | 1.0014 | 0.9976..1.0153 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 168.818 | 169.035 | 1.0013 | 0.9755..1.0053 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 185.657 | 185.590 | 0.9996 | 0.9746..1.0271 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 163.230 | 163.667 | 1.0027 | 0.9924..1.0145 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `serialise.to_json` | us | 42.466 | 19.618 | 0.4620 | 0.4602..0.4629 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `serialise.to_dict` | us | 40.047 | 27.638 | 0.6901 | 0.6713..0.7129 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `serialise.pickle` | us | 105.161 | 10.363 | 0.0985 | 0.0982..0.0989 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `shortcut.answer` | us | 5.488 | 0.748 | 0.1364 | 0.1339..0.1383 |
| b-gate-2026-12-28-macos-arm64-cp314-2.json | macos-arm64 | cp314 | `subclass.instantiate` | us | 58.006 | 8.001 | 0.1379 | 0.1372..0.1391 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `parse.response.getUpdates.100` | us | 3,720.345 | 500.155 | 0.1344 | 0.1326..0.1357 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `parse.update.media.large` | us | 191.041 | 26.682 | 0.1397 | 0.1361..0.1462 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `parse.update.callback` | us | 21.683 | 2.884 | 0.1330 | 0.1323..0.1349 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `access.filter.magic` | us | 0.579 | 0.324 | 0.5601 | 0.5587..0.5623 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `memory.retained.child.chat` | B | 2,839 | 1,268 | 0.4467 | 0.4456..0.4473 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `memory.retained.child.user` | B | 1,605 | 1,266 | 0.7886 | 0.7861..0.7903 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `memory.retained.materialised` | B | 43,376 | 14,067 | 0.3243 | 0.3243..0.3244 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `memory.retained.raw` | B | 64,548 | 16,207 | 0.2511 | 0.2511..0.2512 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=on]` | us | 354.410 | 357.781 | 1.0095 | 1.0058..1.0110 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.5routers-30handlers[fsm=off]` | us | 301.830 | 302.348 | 1.0017 | 0.9776..1.0285 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=on]` | us | 24.759 | 25.050 | 1.0117 | 1.0082..1.0144 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=first,fsm=off]` | us | 19.235 | 19.027 | 0.9892 | 0.9553..1.0390 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=on]` | us | 104.794 | 106.518 | 1.0164 | 1.0100..1.0206 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=mid,fsm=off]` | us | 90.761 | 91.578 | 1.0090 | 0.9886..1.0415 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=on]` | us | 170.214 | 173.728 | 1.0206 | 1.0001..1.0229 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=last,fsm=off]` | us | 149.885 | 151.445 | 1.0104 | 0.9834..1.0367 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=on]` | us | 165.533 | 168.695 | 1.0191 | 1.0129..1.0203 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `dispatch.routing.52-handlers.routing-keys[position=unhandled,fsm=off]` | us | 145.068 | 146.880 | 1.0125 | 0.9831..1.0399 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `serialise.to_json` | us | 42.849 | 19.450 | 0.4539 | 0.4426..0.4668 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `serialise.to_dict` | us | 39.971 | 27.553 | 0.6893 | 0.6855..0.6909 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `serialise.pickle` | us | 100.344 | 10.099 | 0.1006 | 0.1003..0.1012 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `shortcut.answer` | us | 5.198 | 0.734 | 0.1413 | 0.1374..0.1425 |
| b-gate-2026-12-28-macos-arm64-cp313-2.json | macos-arm64 | cp313 | `subclass.instantiate` | us | 55.043 | 7.911 | 0.1437 | 0.1425..0.1439 |

Cost, `b-gate-2026-12-27-linux-x86_64-cp313-cost-52184469331-1.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 15.039 | s |
| helper-edit rebuild, dev (median of 3) | 1.955 | s |
| .so size, dev | 38658680 | B |
| cold build, release | 22.316 | s |
| helper-edit rebuild, release (median of 3) | 11.962 | s |
| .so size, release | 2210536 | B |
| _core import, release (median of 7 processes) | 0.674 | ms |
| _core import footprint, release (median of 7) | 160092160 | B |
| codegen units, release (-C save-temps) | 16 |  |
| unit object size, total | 4749128 | B |
| unit object size, largest | 436232 | B |
| unit object size, median | 283752.0 | B |

Cost, `b-gate-2026-12-28-macos-arm64-cp313-cost-2.json`:

| item | value | unit |
|---|---|---|
| cold build, dev | 13.054 | s |
| helper-edit rebuild, dev (median of 3) | 1.426 | s |
| .so size, dev | 10882608 | B |
| cold build, release | 15.536 | s |
| helper-edit rebuild, release (median of 3) | 6.909 | s |
| .so size, release | 2004608 | B |
| _core import, release (median of 7 processes) | 1.013 | ms |
| _core import footprint, release (median of 7) | 145457296 | B |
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

The gate is not passed, so no item is confirmed: every item below is **open**. None is withdrawn either: the spike is
not reverted and the gate-conditional plans stay `todo`. D1, D6 and D17 are not in D104's conditional set and are not
affected.

| Item | What it is | Status |
|---|---|---|
| D4 | D104 conditional set | open |
| D11 | D104 conditional set | open |
| D14 | D104 conditional set (CallbackData without pydantic) | open |
| D53 (mechanism) | D104 conditional set | open |
| D83 | D104 conditional set | open |
| D84 | D104 conditional set | open |
| D85 | D104 conditional set | open |
| D86 | D104 conditional set | open |
| D87 | D104 conditional set | open |
| D91 | D104 conditional set | open |
| D92 | D104 conditional set | open |
| D93 | D104 conditional set | open |
| D94 | D104 conditional set | open |
| D95 | D104 conditional set | open |
| D102 | D104 conditional set (one-crate layout) | open |
| D103 | D104 conditional set (independent bound views) | open |
| D105 | Also dependent: unknown fields as attributes (deferred in B-05, no `__getattr__`) | open |
| D106 | Also dependent: cached tuples | open |
| D107 | Also dependent: mechanism, nearest decoded union absorbs malformed data | open |
| D108 | Also dependent: raw / value semantics | open |
| D109 | Also dependent: reserved native names (the overlay rename rule itself survives) | open |
| D16 | Also dependent: thin re-exports from `_core` | open |
| D26 | Also dependent: this gate (a redesign gets its own gate) | open |
| D99 | Also dependent: unknown kwargs on Rust method classes | open |
| D25 / D117 / PD-07 | Also dependent: lazy text on frozen Rust fields, rendered by the Rust encoder | open |
| D96 rationale | Also dependent: generated method classes not subclassable | open |
| PD-15 | Also dependent: entity kernel in Rust (reopen placement) | open |
| PD-30 | Also dependent: C-18 golden-diff duty | open |
| Research 02 section 5.1 | Mechanism: `*_ext.rs` + `.pyi` fragment workflow, Rust type / method emitters | open |
| Research 08 section 7 items 11-16 | Mechanism: placement rules | open |
| README breaking change 1 | Not pydantic, native API | open |
| README breaking change 2 | All immutable, D15 as realised | open |
| README breaking change 3 | Subclass `register` | open |
| README breaking change 12 | CallbackData without pydantic (D14) | open |
| README breaking change 18 | `model_dump_json` wire names | open |
| README breaking change 19 | JSON-shaped extras | open |
| README breaking change 22 | `as_` new view (as built: returns `self` for the view's own bot, B-07 #1) | open |
| README breaking change 23 | Tuples | open |
| Plans, Gate-conditional `yes` | C-14, C-18, C-19, C-20, C-21, C-27, D-07, D-08, D-09, D-10, D-11, D-12, D-13, D-14, D-15, D-16, D-17, E-09, F-11, F-12, G-06, G-09, H-12, H-13, H-16, H-17, H-20, I-04, I-06, I-17 (30 plans; `v4/plans/README.md:172-298`) | open (stay `todo`) |
| Plans, Gate-conditional `partial` | C-13, E-14 (re-plans only the gate-dependent part), E-21 (same) (3 plans; `v4/plans/README.md:171,216,223`) | open (stay `todo`) |
| D1 (mandatory Rust core) | Not in D104's list | not affected |
| D6 (butcher in Rust) | Not in D104's list | not affected |
| D17 (single maturin distribution) | Not in D104's list | not affected |

## Proposed decision entries

For `v4/research/README.md`, table `| # | Decision | Choice |`, after D122. D124 was recorded here before the round-2
re-run, as `benchmarks/AGENTS.md` asks for a change to what a frozen workload measures. D125 is the open noise decision
(*Options for the noise question*): four alternative drafts, A–D, of which one is copied.

| D123 | Spike gate | **Model-layer spike gate: not passed on 2026-12-28 (round 2).** The B gate (`benchmarks/b_gate/gate.toml`) judged NO-GO in two rounds. In round 1, `dispatch.routing.52-handlers` failed "no slower" on every gated platform and interpreter (median of cell ratios 1.03–1.08 against 1.00). In round 2, after D124, the row runs at parity and still fails on three of the four gated rows: the median is 1.0007 and 1.0062 on Linux x86_64 against 1.00, and one macOS cp313 cell's CI upper bound is 1.065 against 1.05. Repeats of the same commit land on both sides of 1.00 (0.968–1.009). Every other gated item measured validly passes (parse 5.7–9.4× against 3×, memory 4.4–5.5× against 4×, access, encode, sustained GC, semantic ids). Results, raw samples and run records: [`benchmarks/b_gate/RESULT.md`](../../benchmarks/b_gate/RESULT.md). There is no rollback: the spike stays, the thresholds stay frozen, and the next step is open. D104's conditional set (D4, D11, D14, D53 mechanism, D83–D87, D91–D95, D102, D103), the dependent decisions and the Gate-conditional plans stay open (plans `todo`, not `blocked`); D1, D6 and D17 are not affected. Void list: RESULT.md ([19](19-review-resolutions.md) D104, [13](13-aiogram-rust-review.md)) |
| D124 | Spike gate | **Dispatch workloads: the native side's type checks take the native class first.** The B-12 dispatch workloads reach the tag's `Command` filter and `UserContextMiddleware`. On the native side these now check `isinstance(x, (native class, tag class))` (`benchmarks/b_gate/dispatch/scratch.py`, `_OWN_CLASS`), because 4.x code checks against its own class. Before, a native view passed them only through the ABC shim, at 310–600 ns per check against 21–36 ns for the 3.x side's exact-type path; 27 checks at `last` made the whole round-1 gap (RESULT.md, *Where the dispatch gap comes from*). The 3.x side, the thresholds and every other workload are unchanged. Round 1 stays recorded in `benchmarks/results/round-1/`; round 2 re-measures every gated row from the commit that made the change. |
| D125 (draft A) | Spike gate | **"No slower": an allowance of 0.02 on the median.** For the no-slower workloads, `gate.toml` `median_max` becomes 1.02; the per-cell rule (95% bootstrap CI upper bound ≤ 1.05) stays. Reason: at parity, the median of the cell ratios falls on either side of 1.00 from run to run (seven medians of one commit: 0.968–1.009; the Linux A/A probe of identical code: 0.970–1.000), so a bound of 1.00 decides on noise. 1.02 still fails every round-1 row (lowest median 1.031). Recorded before a re-run; the verdict comes from round 3. RESULT.md, *Options for the noise question*. |
| D125 (draft B) | Spike gate | **"No slower": one pooled non-inferiority bound.** The two no-slower checks become one: the upper bound of the 95% bootstrap CI of the geometric mean of the cell ratios is ≤ 1.02 (each resample redraws every cell's samples), and no cell's CI upper bound is above 1.10. Reason: the per-cell bound on 7 + 7 samples fails on one noisy cell (macOS cp313 `first, fsm=off`: ratio 1.0035, CI upper 1.0654), and the median bound decides on noise at parity. The pooled bound fails every round-1 row (1.029–1.079) and passes every round-2 row (0.998–1.005) and the Linux A/A probe. It needs a judge rule with tests. Recorded before a re-run; the verdict comes from round 3. RESULT.md, *Options for the noise question*. |
| D125 (draft C) | Spike gate | **"No slower": three attempts, combined, for the dispatch workload.** `dispatch.routing.52-handlers` is judged on three valid attempts per platform × interpreter instead of the first (the encode workloads keep the first valid attempt): the median of the three row medians must be ≤ 1.00 and, per cell, the median of the three CI upper bounds ≤ 1.05. The thresholds are unchanged. Reason: one attempt reads the runner VM and the moment as much as the code (Linux cp314 at one commit: 1.0062 on a Xeon 6975P-C runner, 0.9677 on an EPYC 9V74 one). It costs two dispatch-only compares per row and round, and needs a judge change. Recorded before a re-run; the verdict comes from round 3. RESULT.md, *Options for the noise question*. |
| D125 (draft D) | Spike gate | **"No slower" stays as frozen.** The median bound stays at 1.00 and the per-cell bound at 1.05, with no allowance; the dispatch row passes in a round where every median lands at or below 1.00. Reason: the rule states the promise that a 3.x bot is not slower on views, without a margin. Consequence: at round 2's spread (mean 0.994, standard deviation 0.014), a round passes about one time in five before the cell rule. The gate stays NO-GO until one does, or until the native side becomes measurably faster in this row. RESULT.md, *Options for the noise question*. |

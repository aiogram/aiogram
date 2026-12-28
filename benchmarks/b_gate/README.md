# B gate spec

The binding go/no-go of the model spike (milestone B, D104, D121). [`gate.toml`](gate.toml) is the machine-readable
form: B-02 measures what it lists, B-13 judges by it. This page is its rationale. Every entry maps to its source in
`v4/research/`. The spec is frozen. A threshold changes only through a new decision that is recorded **before** a
re-run, never after a failed one (R01, codex §10). Signed off 2026-11-29.

## Binding thresholds

Verbatim from the README roadmap, B row (`v4/research/README.md`):

> gate vs optimised 3.x, warm on pyo3 ≥0.30, Linux + macOS: parse ≥3×, memory ≥4× (incl. accessed trees and a child retained from a batch), first access ≤2×, warm access ≤1.6×, end-to-end dispatch no slower; `getUpdates` batch + `sendMessage` response paths (B24); cache/GC/teardown tests pass. **Fail → redesign the model layer**

GO needs every gated workload and every semantic test to pass on every gated platform × interpreter. Anything else is
NO-GO; there is no partial go and no fallback (D104).

## Baseline

The optimised-3.x tag `v4-baseline/3.x-optimised` (`e3795187`, A-06), never stock 3.x or an unmerged optimisation
(13 §1, codex §10). The A-06 numbers on `dev-3.x` (`benchmarks/results/`) show the tag has no parse gain over stock
3.34.0: ratios 0.98-1.03, because 3x-08, 3x-11 and 3x-12 are not in it. So parse ≥3× here means about 3× stock 3.34.
Implied native targets, A-06 macOS medians / 3 (memory / 4), truncated to two decimals:

| workload | optimised 3.x | native target |
|---|---|---|
| realistic update | 60.84 µs | ≤ 20.28 µs |
| text.small update | 12.73 µs | ≤ 4.24 µs |
| `getUpdates` × 100 | 4,104 µs | ≤ 1,368.09 µs |
| `sendMessage` response | 12.16 µs | ≤ 4.05 µs |
| retained realistic update | 42.6 KB | ≤ 10.65 KB (≥4×) |

These are orientation only: the gate is judged on ratios, measured as described under *Protocol*. The routing cases
are 4-5× faster than stock on the tag (3x-03, 3x-14), so the dispatch gate compares against a much faster 3.x.

## Entries and sources

| `gate.toml` entry | Choice | Source |
|---|---|---|
| `[baseline]` | The A-06 tag; the tag's dispatcher / filters / fsm / types on both sides of the dispatch run | README B row, 13 §1, codex §10, A-06 |
| `[toolchain]` | pyo3 ≥0.30, release build | 13 B6, 01 §5.6 |
| `[platforms]` | Gated: Linux x86_64 + uvloop, macOS arm64. Informational: Linux arm64. Windows not measured | README B row, 01 §5.6, codex §10 |
| `[interpreters]` | Gated: CPython 3.13, 3.14. Informational: 3.11, 3.14t, 3.15 | 01 §5.6, D8 |
| `[protocol]` | Median of 7, GC off, interleaved A/B in one session, p5/p95 + raw samples, no best-of-N | 01 §5.6, codex §10, A-05 |
| `[protocol.warmup]` | 20 `sendMessage` + `getUpdates` round-trips through aiohttp against the local fake Bot API | 01 §5.6, 13 B6 |
| `[protocol.drift]` | The frozen B-02 baseline JSON is a machine check: a 3.x side off by >10% makes the run invalid | codex §10 |
| `[memory]` | Fresh-subprocess current-RSS delta / N=100k (statm on Linux, `phys_footprint` on macOS), allocator + tracemalloc alongside | R04, 19 R04, A-05 |
| `parse.*` | ≥3× each: realistic, text.small, `getUpdates` × 100 through the envelope, `sendMessage` response | README B row, 01 §5.2, 13 B24 |
| `access.first.*` | ≤2×, native first read (materialisation included) vs pydantic read on a parsed object | README B row, 01 §5.2 |
| `access.warm.*` | ≤1.6×, the same path again on the same view, plain getters | D26, 13 §5 |
| `memory.retained.*` | ≥4×: untouched, typical access, one `Message` child from a batch | README B row, R04, 19 R04 |
| `memory.sustained-gc` | GC on 10 min, RSS growth ≤5% over the last 5 min | R04, 01 §5.2 |
| `dispatch.routing.52-handlers` | No slower, every position × FSM variant, no rejectors | D26, 13 §5, 01 §5.4, B-12 |
| `encode.*`, `remount.flat` | Hard floors: encode no slower than 3x-09; re-mount O(1) | 01 §5.2, D103, 09 #9 |
| other `informational` workloads | Reported, not judged | 01 §5.2, codex §10 |
| `[[semantic]]` | Named tests of B-11 / B-07, pass / fail | R03, R02, 01 §5.5 |
| `[types]` | The spike type list | 01 §5.1, PD-30, B-04 |

## Decisions

Each one closes a point the B row leaves open.

1. **Parse is scoped per workload.** Each gated decode workload passes ≥3× on its own, on every gated platform ×
   interpreter. There is no aggregate, so a weak path can't hide behind a strong one. B24 wants the batch path and
   the response path judged, not only direct parsing.
2. **The gated batch is `response.getUpdates.100.spike`.** `response.getUpdates.100` holds inline_query,
   wide-sparse and richtext updates, about 20 types outside the spike set. Those would decode as opaque (skipped,
   not parsed) and inflate the native ratio. The spike batch keeps the same 20-slot pattern with only in-set
   updates: 40 text.small, 35 realistic, 20 callback and 5 media.large as `channel_post`. The original batch is
   informational.
3. **First access** is the native first read of a fixed path on a freshly decoded view, wrapper materialisation
   included. It is compared with the pydantic read of the same path on an already-parsed object, ≤2×. The objects
   are decoded untimed, and one path read per object is timed. The path is set per fixture, because the realistic
   update is a photo with a caption and text.small has no entities:
   - realistic: `message.caption`, `message.from_user.id`, `message.chat.id`, `message.caption_entities[0].type`;
   - text.small: `message.text`, `message.from_user.id`, `message.chat.id`.
4. **Warm access** is the same path read again on the same view, ≤1.6×. D26's "warm raw access" means a plain
   attribute getter, not `.raw`.
5. **Memory estimator.** Per-object bytes are the RSS of a fresh subprocess holding 100 000 objects, minus an empty
   subprocess with the same imports and one decode, divided by N. RSS is the current resident footprint on both
   gated platforms: `/proc/self/statm` on Linux, as A-05 reads it, and `task_info` `phys_footprint` on macOS (B-02 adds
   it). A-05's macOS fallback, the peak `ru_maxrss`, never falls, so it can't show a drop in the sustained run, and for
   the retained child it counts a batch that was already dropped. The B-02 counting
   allocator and tracemalloc are reported next to it, never alone, because tracemalloc can't see Rust allocations
   (R04).
6. **Memory gating.**
   - Gated ≥4×: untouched retained updates, retained updates after the typical-access path (3), and the retained
     child (7).
   - Informational: the fully materialised tree, `.raw` / `to_dict()` use and the GC-on sustained throughput.
   - The sustained run is pass/fail on its own bound: no monotonic RSS growth above 5% over the last 5 of 10 minutes.
7. **Retained child.** `result[1].message`, the first realistic-shaped `Message`, is kept from each decoded
   100-update spike batch, and the batch is dropped. That makes it a typical message; with per-update byte copies
   (19 §3.3) it must not pin the batch. `result[0].message.chat` (the A-05 / A-06 case) and a retained `User` are
   informational: per-update copies plus a shared tree make ≥4× unlikely for tiny children.
8. **"No slower"** means two things:
   - in every cell (4 positions × FSM on/off), the upper bound of the 95% bootstrap CI of native / baseline is ≤1.05;
   - the median of the cell ratios is ≤1.02, on each gated platform × interpreter.

   A systematic slowdown still fails. The median bound was 1.00 until D125, which set 1.02 before round 3 of B-13:
   at parity a row's median fell on either side of 1.00 from run to run (round 2: 0.968–1.009 for one commit; the
   Linux A/A probe of identical code: 0.970–1.000), so 1.00 decided on noise (`RESULT.md`, *Options for the noise
   question*).
9. **Dispatch workload.** The router is `routing.52-handlers`: 03 §2, dp→r1→r2→r3, 26 `Command` + 26 `F.text ==`, 2
   outer + 2 inner middlewares, first / mid / last / unhandled, FSM on and off. A-10 pins no other "realistic
   router". Both sides run the tag's dispatcher and only the model layer differs: `dev-4.x` already has a different
   dispatcher (E-02), and that must not be credited to, or charged against, the model. `routing.5routers-30handlers`
   is informational.
10. **`routing_keys()`.** 01 §5.4's "with `routing_keys()`" is read as follows: `routing_keys()` exists (B-05) and its
    precompute variant is informational. The gated dispatch runs without compiled rejectors, so routing gains (E-09)
    are not credited to the model layer.
11. **The other 01 §5.2 benchmarks** are informational. There are two hard floors:
    - the `SendMessage` encode is not slower than the tag's 3x-09 JSON body (rule 8, on `request.sendMessage.plain`
      and `.defaults`);
    - re-mount is O(1): the native re-mount median on the realistic update divided by the one on text.small is
      ≤1.25. A copy of the tree (29 vs 4 models) does not fit under that bound.

    `to_json` / `to_dict`, the pickle round-trip, the shortcut up to the coroutine, registered-subclass instantiation
    and the magic-filter resolve are informational.
12. **Protocol.**
    - Median of 7, GC off, p5/p95 and raw samples kept, absolute µs / bytes next to every ratio, and no absolute
      threshold.
    - Warm-up is 20 `sendMessage` + `getUpdates` round-trips through the aiohttp session against the harness's local
      fake Bot API. This reads 01 §5.6's "20 real requests" so that `Py` objects have been dropped detached and
      pyo3's reference pool is armed (13 B6).
    - Best-of-N figures are never compared.
13. **Ratio source.** Each B-13 run measures both sides interleaved in one machine session (codex §10). B-02's
    frozen baseline JSON only checks the machine: if the 3.x side's median is off the frozen one by more than 10%, the
    run is invalid, not failed, and is re-run. That is decided on the 3.x side alone, before any ratio is read.
14. **Interpreters.** Gated: CPython 3.13 and 3.14. Informational: 3.11 and 3.14t, so free-threading has numbers
    even though D8 has no performance gate, and 3.15.
15. **Platforms.** Gated: Linux x86_64 with uvloop, on a real x86_64 host (B-13 records both sides there, since A-06
    had no x86_64 machine), and macOS arm64. Linux arm64 is informational: A-06 ran it in a container on the same
    Mac, so it is not an independent architecture point. Windows is not gated.
16. **Spike types** (B-04). The closure of the gated fixtures is `Update`, `Message`, `User`, `Chat`,
    `MessageEntity`, `PhotoSize`, `TextQuote`, `InlineKeyboardMarkup`, `InlineKeyboardButton` and `CallbackQuery`.
    Added to it:
    - `InaccessibleMessage` + `MaybeInaccessibleMessage`, for the predicate-union mechanism (D85, D107);
    - the four `MessageOrigin*` + `MessageOrigin`, for the tagged union with `Unknown` variants. They appear in no
      gated fixture;
    - `LinkPreviewOptions` and `ReplyParameters`, for `SendMessage`.

    Typed `Update` fields: `message`, `edited_message`, `channel_post`, `callback_query`. Every gated fixture decodes
    with no opaque field. `tests/test_core/test_gate_spec.py` checks the closure with the 3.x models.

## Semantic gates

Named tests, each run on cp311 and cp314t. B-11 and B-07 create them under these names, and B-13 maps results to
gate items by id:

| id | test | source |
|---|---|---|
| `R03.concurrent-first-access` | concurrent first access returns one wrapper | R03, 01 §5.5 |
| `R03.reentry-no-deadlock` | callback re-entry can't deadlock | R03 |
| `R03.cycles-collectable` | cycles through Bot / session are collectable | R03 |
| `R03.teardown` | interpreter teardown with live views on 3.11 and free-threaded builds | R03 |
| `R02.bound-views-no-redirect` | two bots can't redirect each other's shortcuts | R02, D103 |

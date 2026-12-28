# Frozen B gate baselines

`b-gate-baseline-<platform>-<cpXY>.json` is the optimised 3.x side (`v4-baseline/3.x-optimised`) of every
`gate.toml` workload (`report <run.json> --baseline <file>` checks drift against it; see `benchmarks/README.md`).
A baseline is recorded once per machine state and not edited afterwards; a file replaced by a later recording
moves, bytes unchanged, to `superseded/`, which the judge does not read.

| File | Platform | Interpreter |
|---|---|---|
| `b-gate-baseline-macos-arm64-cp313.json` | macOS, Apple Silicon, AC power | uv CPython 3.13.7, recorded by B-13 |
| `b-gate-baseline-macos-arm64-cp314.json` | macOS, Apple Silicon, AC power | uv CPython 3.14.2 (GIL), recorded by B-13 |
| `b-gate-baseline-macos-arm64-cp314t.json` | macOS, Apple Silicon | uv CPython 3.14.10, free-threaded (recorded as `cp314`; renamed by B-13, bytes unchanged) |
| `b-gate-baseline-linux-arm64-cp313.json` | Linux arm64, OrbStack container on the same Mac | `ghcr.io/astral-sh/uv:python3.13-bookworm` |
| `b-gate-baseline-linux-arm64-cp314.json` | Linux arm64, OrbStack container on the same Mac | `ghcr.io/astral-sh/uv:python3.14-bookworm` |

- Command: `python -m benchmarks run --ref v4-baseline/3.x-optimised --cases gate --out <file>`.
- Duration: one file takes about an hour on macOS and 90–120 minutes in the container.
  Record on a quiet machine, on AC power: this Mac's battery profile has Low Power Mode on, which makes every
  timing about 1.45× slower (memory rows are unaffected).
- Harness: the B-02 files (cp314t, linux-arm64) were recorded at commit `09669074` and predate the `env.harness`
  field; later files record it.
- `superseded/`: the B-02 macOS cp313 file, and B-13's macOS cp314 and cp313 dispatch files. They were recorded
  fully or partly on battery, and B-13 found it out when its AC compares drifted about −30% from them. Also B-13's
  first round-2 macOS cost record (`b-gate-2026-12-28-macos-arm64-cp313-cost.json`), taken on a dirty tree and
  recorded again as `…-cost-2.json`.
- `round-1/`: every document of the first B-13 gate round (compares, the Linux per-run baselines, semantic ids,
  cost) and its `RESULT.md`, bytes unchanged. D124 changed what the dispatch workload's native side measures, so
  round 2 re-measures every gated row from a new commit; the judge reads only this directory's top level.
- `round-2/`: the same for round 2 (measured at `c2eccb5b`). D125 changed the "no slower" median bound in `gate.toml`,
  so round 3 re-measures every gated row from a new commit.
- `attribution/`: B-13 direction 3 (`benchmarks/b_gate/attribution.py`), informational, never judged.
- linux-x86_64: every gate workflow job records the baseline of its case group on its own runner VM right before
  its compare (`b-gate-baseline-linux-x86_64-<cpXY>-<group>-<run>.json`). Each run record carries `env.boot`, a
  hash of the machine's boot session, and the judge checks a compare against the baseline of the same session.
- The machine was shared with other builds; recording started at load ~1.5. The Linux files are informational
  (a VM on the same host), not a separate machine.

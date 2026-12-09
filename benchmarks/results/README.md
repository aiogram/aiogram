# Frozen B gate baselines

`b-gate-baseline-<platform>-<cpXY>.json` is the optimised 3.x side (`v4-baseline/3.x-optimised`) of every
`gate.toml` workload, recorded once and never re-recorded (`report <run.json> --baseline <file>` checks drift against it; see `benchmarks/README.md`).

| File | Platform | Interpreter |
|---|---|---|
| `b-gate-baseline-macos-arm64-cp313.json` | macOS, Apple Silicon | uv CPython 3.13 |
| `b-gate-baseline-macos-arm64-cp314t.json` | macOS, Apple Silicon | uv CPython 3.14.10, free-threaded (recorded as `cp314`; renamed by B-13, bytes unchanged) |
| `b-gate-baseline-linux-arm64-cp313.json` | Linux arm64, OrbStack container on the same Mac | `ghcr.io/astral-sh/uv:python3.13-bookworm` |
| `b-gate-baseline-linux-arm64-cp314.json` | Linux arm64, OrbStack container on the same Mac | `ghcr.io/astral-sh/uv:python3.14-bookworm` |

- Command: `python -m benchmarks run --ref v4-baseline/3.x-optimised --cases gate --out <file>`.
- Duration: one file takes about an hour on macOS and 90–120 minutes in the container.
  Record on a quiet machine.
- Harness: commit `09669074`. These files predate the `env.harness` field, so they do not record it.
- No dispatch rows: the dispatch workloads' 3.x side is B-12's, which adds its own baseline.
- linux-x86_64 has no baseline: drift reports `no-baseline` there until one is recorded.
- The machine was shared with other builds; recording started at load ~1.5. The Linux files are informational
  (a VM on the same host), not a separate machine.

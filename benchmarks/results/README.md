# 3.x baselines (A-06)

Medians of 7 samples from the A-05 harness (`uv run python -m benchmarks run`), all cases. Raw samples are in the JSON files next to this file. `ratio` = optimised / stock, below 1 is faster or smaller.

- **stock**: release `v3.34.0` (`ef9db25b`).
- **optimised**: tag `v4-baseline/3.x-optimised` = `dev-3.x` at `e3795187`. Merged quick wins: 3x-01 (#2111), 3x-03 (#2112), 3x-07 (#2110), 3x-09 (#2107), 3x-14 (#2106). 3x-08, 3x-11 and 3x-12 are dropped / moved to 4.0 and are not in this baseline; 3x-04, 05, 06, 13 and 17 are not merged.
- Stock and optimised ran one after the other in the same session on one machine (not interleaved; use `compare` for a delta).

| file pair | machine | Python | loop |
|---|---|---|---|
| `3.x-*-macos.json` | Apple M2 Pro, 10 cores, macOS-27.0.1-arm64-arm-64bit-Mach-O | 3.15.2 | uvloop |
| `3.x-*-linux-arm64.json` | (not reported by the container), 10 cores, Linux-7.2.12-orbstack-00394-gbecdd6130068-aarch64-with-glibc2.36 | 3.13.11 | uvloop |

**Linux x86_64 is not recorded.** No x86_64 Linux machine was available for this run, so the Linux pair is `linux-arm64`: a native `linux/arm64` Docker container (OrbStack VM, Python 3.13) on the same Apple M2 Pro Mac as the macOS pair (Python 3.15). It is not a substitute for the gate's x86_64 numbers: B-13 measures Linux x86_64 with uvloop itself, and the files here only hold the 3.x side of those ratios on arm64. No low-core runner was used.

Gate metrics:

### macos

| metric | unit | stock | optimised | ratio |
|---|---|---|---|---|
| `update.realistic` | us | 59.26 µs | 60.84 µs | 1.027 |
| `update.text.small` | us | 12.59 µs | 12.73 µs | 1.011 |
| `response.getUpdates.100` | us | 4,140.03 µs | 4,104.27 µs | 0.991 |
| `response.sendMessage` | us | 11.98 µs | 12.16 µs | 1.015 |
| `memory.update.retained-100k` | B | 42.6 KB | 42.6 KB | 1.000 |
| `memory.response.retained-child` | B | 2.8 KB | 3.0 KB | 1.069 |
| `memory.update.sustained-gc` | us | 59.25 µs | 59.27 µs | 1.000 |
| `import.aiogram` | us | 1,514.6 ms | 380.7 ms | 0.251 |
| `routing.52-handlers[fsm=on]` | us | 2,646.86 µs | 515.10 µs | 0.195 |
| `routing.52-handlers[fsm=off]` | us | 2,452.43 µs | 447.77 µs | 0.183 |
| `routing.5routers-30handlers[fsm=on]` | us | 1,545.65 µs | 389.61 µs | 0.252 |
| `routing.5routers-30handlers[fsm=off]` | us | 1,464.96 µs | 328.21 µs | 0.224 |

### linux-arm64

| metric | unit | stock | optimised | ratio |
|---|---|---|---|---|
| `update.realistic` | us | 60.18 µs | 60.36 µs | 1.003 |
| `update.text.small` | us | 13.00 µs | 13.26 µs | 1.020 |
| `response.getUpdates.100` | us | 4,357.77 µs | 4,266.69 µs | 0.979 |
| `response.sendMessage` | us | 12.69 µs | 12.56 µs | 0.990 |
| `memory.update.retained-100k` | B | 40.6 KB | 40.6 KB | 1.000 |
| `memory.response.retained-child` | B | 3.2 KB | 2.8 KB | 0.886 |
| `memory.update.sustained-gc` | us | 59.45 µs | 60.69 µs | 1.021 |
| `import.aiogram` | us | 1,248.8 ms | 337.4 ms | 0.270 |
| `routing.52-handlers[fsm=on]` | us | 2,294.24 µs | 568.73 µs | 0.248 |
| `routing.52-handlers[fsm=off]` | us | 2,166.45 µs | 487.31 µs | 0.225 |
| `routing.5routers-30handlers[fsm=on]` | us | 1,444.85 µs | 425.46 µs | 0.294 |
| `routing.5routers-30handlers[fsm=off]` | us | 1,383.33 µs | 361.52 µs | 0.261 |

## Noise calibration

`compare --base HEAD --head HEAD` on the same machine before the runs (`update.realistic`, `update.text.small`, `response.sendMessage`, `routing.52-handlers`):

```
macOS (Apple M2 Pro):
case                                         unit         base         head   ratio  Δ median   95% CI (bootstrap)   MWU p            head p5..p95
update.realistic                               us       85.091       85.889   1.009     +0.9%       [-1.8%, +2.4%]   0.620          84.400..92.478
update.text.small                              us       18.178       18.283   1.006     +0.6%       [-0.6%, +1.2%]   0.259          18.194..18.724
response.sendMessage                           us       17.554       17.678   1.007     +0.7%       [+0.1%, +1.6%]   0.026          17.542..17.840
routing.52-handlers[fsm=on]                    us      746.854      738.994   0.989     -1.1%       [-3.2%, +0.4%]   0.209        731.343..761.953
routing.52-handlers[fsm=off]                   us      650.371      640.406   0.985     -1.5%       [-9.7%, -0.4%]   0.004        515.961..649.074

Linux arm64 (Docker/OrbStack on the same Mac):
case                                         unit         base         head   ratio  Δ median   95% CI (bootstrap)   MWU p            head p5..p95
update.realistic                               us       61.395       60.374   0.983     -1.7%       [-2.3%, -0.6%]   0.026          60.235..62.706
update.text.small                              us       13.207       12.900   0.977     -2.3%       [-2.7%, -1.6%]   0.001          12.862..12.983
response.sendMessage                           us       12.590       12.850   1.021     +2.1%       [+0.5%, +3.6%]   0.011          12.643..13.395
routing.52-handlers[fsm=on]                    us      557.119      555.633   0.997     -0.3%       [-0.6%, +0.5%]   0.710        554.261..563.933
routing.52-handlers[fsm=off]                   us      492.007      488.871   0.994     -0.6%       [-1.2%, -0.5%]   0.026        486.404..497.014
```

## Notes

- The ratios that move clearly are `import.aiogram` (about 0.25-0.27 of stock, 3x-07) and the routing cases (about 0.18-0.29; `routing.52-handlers` is timed as one iteration over all its events). Gate metrics `update.*`, `response.*` and the retained-memory cases stay near 1.0 (0.98-1.03); the exceptions among all cases are listed below, taken from `benchmarks report` of each pair, not interleaved, so treat them as unconfirmed.
- Deviation from the estimate in 01 §2 ("about 1.7x parse and about 5x import, est.", for the whole set of quick wins): the measured parse ratio of the optimised baseline is 0.98-1.03, i.e. no gain, and import is 3.7-4.0x faster (0.25-0.27), not 5x. The parse gain was expected from 3x-08, 3x-11 and 3x-12, which are not part of this baseline.
- Request cases (3x-09): `request.sendMessage.*` and `request.raw-extra-kwargs` are 8-13% faster on macOS. Without a JSON body the file cases are slower: `request.sendMediaGroup.files` +8.1% (macOS and Linux, CI excludes 0) and `request.sendPhoto.upload` +4.1% on Linux (+4.4% on macOS, CI includes 0).
- Other differences outside the gate metrics: `update.richtext` +5.0% on macOS (+0.2% on Linux), `update.text.small` +2.0% on Linux, `memory.response.retained-child` -11.4% on Linux (+6.9% on macOS, CI includes 0).

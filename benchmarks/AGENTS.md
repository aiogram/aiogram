# Benchmarks and corpus (`benchmarks/`, `dev-4.x`)

- Pinned inputs for benchmarks and differential oracles; schema in `benchmarks/corpus/README.md`. `benchmarks/` is dev tooling, excluded from the sdist and wheel.
- Append-only: never edit a pinned file, add a new id. Every file needs a `MANIFEST.toml` entry with its sha256; `tests/test_corpus_manifest.py` enforces this and rejects anything matching a bot-token pattern. Corpus files are `-text` in `.gitattributes` so Windows checkouts keep the hashed bytes; keep new corpus paths under that rule rather than normalising line endings in the hash.
- `on_3x` records whether current 3.x decodes each update/response input. A change that makes 3.x accept or reject one (e.g. a forward-compat fallback) updates that field in the same PR.
- A corpus input that a 4.x plan needs is still authored on `dev-3.x` (PD-12). Land it there, then add the same
  `MANIFEST.toml` entry on the 4.x branch at the same position, byte for byte (B-00). The next sync then merges
  without a conflict.
- The B gate spec `benchmarks/b_gate/gate.toml` (B-00) is frozen: a threshold or workload changes only through a
  decision recorded before a re-run. `tests/test_core/test_gate_spec.py` pins each input's sha256 and decodes every
  gated update/response fixture with the 3.x models, which must stay within its `[types]` list.
- Real traces: record with `benchmarks/record/recorder.py` into the gitignored `benchmarks/record/raw/`, commit only the output of `benchmarks/record/redact.py`, after a manual review.
- Harness (A-05): `uv run python -m benchmarks run|compare|report`; the method, the CLI and how to read `compare` are
  in `benchmarks/README.md`. Cases are keyed by corpus ids and reach aiogram only through
  `benchmarks/adapters/aiogram3.py`. `compare` caches exported trees and venvs per sha in the gitignored `.benchmarks/`
  (delete it to rebuild), and `make bench` runs every case (about 10 minutes).
- B gate side (B-02): `benchmarks/cases/gate.py` registers one case per `gate.toml` workload, which calls only the
  adapter's `GATE` hooks. A spike plan registers a native workload by adding its hook to `adapters/aiogram4.py`
  `GATE`; never let a 3.x function stand in there, since an absent hook is what reports `missing`. `adapters.load()`
  picks `aiogram4` by `find_spec("aiogram._core")`, because dev-4.x still reports a 3.x `__version__`.
- `make bench` builds with the `alloc-stats` cargo feature (a counting `#[global_allocator]`, `_core._alloc_stats()`),
  and a plain `uv run` afterwards rebuilds the extension without it: use `uv run --no-sync`. The feature replaces the
  test-only allocator of `decode/tests/alloc.rs` (two global allocators can't coexist), so run
  `cargo test -p aiogram-core --features alloc-stats` too after touching either.
- RSS self-checks retain written bytes (`b"x" * n`): zero pages are not resident and read 0. On macOS, uv's
  CPython 3.15 keeps a freed 100 MB block in `phys_footprint` (Homebrew's 3.14 releases it), so a probe that
  allocates and frees a large block before the measured one reads near 0.
  Below pydantic 2.11 `import aiogram` alone is ~500 MB RSS, and two fresh children differ by ±6.5 MB: the
  self-check test skips there (lowest-direct-deps CI job).
- The bench builds every `routing/*.toml` topology, and its adapter knows only `command`, `text_eq` and `pass`. A
  topology using any other kind (all the A-10 oracle scenarios) carries `bench = false`;
  `tests/test_differential_routing.py` enforces both sides. The PR CI does not run the bench, so a missed key only
  shows in the weekly Benchmarks run.

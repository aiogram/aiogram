# AGENTS.md

This file defines how coding agents should contribute to `aiogram` on `dev-3.x`.

## Scope and defaults

- Base branch: `dev-3.x`
- Python: `>=3.11`
- Main tooling: `uv`, `ruff`, `mypy`, `pytest`, `towncrier`, `butcher`
- Keep diffs focused; avoid unrelated refactors/reformatting.
- Sync `dev-3.x` into a long-lived feature branch with a real merge, never a squash: a
  squash drops the ancestry, and the next sync then conflicts on everything since. To
  repair a lost base, run `git merge-tree --write-tree --merge-base=<real base> HEAD origin/dev-3.x`,
  then `git commit-tree -S <printed tree> -p HEAD -p origin/dev-3.x -m <message>`. `commit-tree` ignores
  `commit.gpgsign`, so always pass `-S`.

## Setup

```bash
uv sync --locked --all-extras --group dev --group test
uv run pre-commit install
```

Note: `uv run pre-commit install` writes hooks to the shared repository `.git/hooks`
(common for all worktrees), not only for the current worktree.

`orca.yaml` runs the same `uv sync` as the setup hook for new worktrees opened in [Orca](https://onorca.dev); it is excluded from the sdist.

## Mandatory local checks before PR

Code style/lint in this repository is enforced via Ruff (`ruff check` + `ruff format`).

Run `ruff check --fix` only on the files you touched: on `tests` or `aiogram` it also rewrites unrelated
files (it did to `tests/test_api/test_client/test_session/test_aiohttp_session.py`); check `git status` after it.

Quick loop (recommended for most PR iterations). `make lint` runs ruff, both mypy passes and the pre-commit hooks exactly as CI does. The pre-commit hooks include fixers (`trailing-whitespace`, `end-of-file-fixer`, `ruff-format`), so `make lint` may modify files in the working tree; review `git diff` afterwards. `pre-commit run --all-files` only sees files git tracks: `git add` new files before `make lint`, or the hooks (`check-json`, `check-toml`, ruff) skip them. During an uncommitted merge `check-merge-conflict` flags every 7-character RST heading underline (`=======`) in `docs/`: commit the merge, then run `make lint`.

```bash
make lint
uv run pytest tests
```

While a merge is in progress, `make lint` fails `check-merge-conflict` on RST heading underlines of exactly seven
`=`: commit the resolved merge, then lint.

The "Tests (lowest direct deps)" job runs mypy against the dependency floors, and it can reject what a local mypy accepts
at the same versions (F-06: no `isinstance` narrowing of `Redis | RedisCluster`). There, a scoped
`# type: ignore[<code>,unused-ignore]` passes in both environments. A local `uv sync --resolution lowest-direct`
rewrites `uv.lock`: restore it afterwards.

The CI test jobs sync with `--no-group dev`, but your local `.venv` has the `dev` group: a test that imports a dev-only
package (PyYAML, for one) passes locally and fails in CI with `ModuleNotFoundError`. Import only runtime, extra or
`test`-group packages in `tests/`.

When touching `.github/**`, also run:

```bash
make lint-workflows
```

Without a GitHub token zizmor runs in offline mode and skips its online audits (known-vulnerable-actions and friends), which CI does run. To reproduce CI exactly, prefix `make lint-workflows` with `GH_TOKEN=$(gh auth token)`.
actionlint runs shellcheck on `run:` scripts only when `shellcheck` is on `PATH` (CI runners have it) and
skips it silently otherwise: install it (`brew install shellcheck`) or a SC#### error shows up only in CI.

To run a test file on another interpreter of the CI matrix (3.11–3.15, 3.14t) without touching `.venv`:

```bash
UV_PROJECT_ENVIRONMENT=/tmp/venv-3.11 uv run -p 3.11 --all-extras --group test pytest tests/<path>
```

On Python 3.14+ `typing.get_type_hints` inside
`__init_subclass__` raises `NameError` for an unquoted reference to the class itself unless it is called with
`format=annotationlib.Format.FORWARDREF`.

Full loop (run before final review request):

```bash
# Run quick loop first, then:
uv run pytest --redis redis://<host>:<port>/<db> tests  # when Redis storage paths are affected
uv run pytest --mongo mongodb://<user>:<password>@<host>:<port> tests  # when Mongo storage paths are affected
uv run --extra docs bash -c 'cd docs && make html'  # when docs or generated API docs are affected
```

If changes touch Redis/Mongo storage behavior, run integration variants too:

```bash
uv run pytest --redis redis://<host>:<port>/<db> tests
uv run pytest --mongo mongodb://<user>:<password>@<host>:<port> tests
```

Run these only if you have accessible Redis/Mongo instances in your environment.


## Testing

Suite strategy (4.0, D88):

- `tests.mocked_bot.MockedBot` for unit tests of one component: queue replies with `bot.add_result_for(...)`, inspect
  `bot.get_request()` / `bot.session.requests`.
- The `aiogram.test` toolkit for new end-to-end scenarios (dispatcher + FSM + scenes + filters + errors).
- No mass rewrite of existing tests onto the toolkit.
- The 100% coverage rule is unchanged.
- Token safety: assert with `tests/token_safety.py` (`FAKE_TOKEN`, `assert_token_absent`). `raise ... from None`
  inside `except` still sets `__context__` (only suppressed), so the helper walks the chain a traceback prints, not
  `__context__` / `.original`, which hold the raw aiohttp error by design.
- The CI test matrix includes Windows: an expected path string written with `/` fails there against code that uses
  `os.sep` or `str(Path)`. Build expected paths with `os.sep` / `Path` (B-02's `test_redact_paths`).
- `aresponses` intercepts every host, `127.0.0.1` included: a test that needs a real unreachable hop (a redirect to
  a closed port) uses `aiohttp.test_utils.TestServer` without the `aresponses` fixture.
- `aiogram.test` deep-copies worlds, including their FSM storage (`tests/test_testing/test_world.py`). A
  `threading.Lock` cannot be copied, so a storage or isolation class that holds one needs `__getstate__` /
  `__setstate__` (the copy gets its own lock) and a `__copy__` that shares it (`MemoryStorage`, F-01).
- Event isolation is on by default on dev-4.x (F-02, D28): a handler that feeds an update of its own FSM key
  (`feed_update` or `env.feed` with the same user and chat) waits forever, and the suite has no per-test timeout.
  Give the inner update another user, or pass `events_isolation=DisabledEventIsolation()`. To name a hanging
  test: `pytest -v -o faulthandler_timeout=30 -o faulthandler_exit_on_timeout=true` (the last line is the test).
- Under the GIL a cross-thread race test can still pass with the lock removed (F-02's 8-thread isolation test
  did). Check such a test against that mutation on 3.14t too:
  `UV_PROJECT_ENVIRONMENT=/tmp/venv-3.14t uv sync -p 3.14t --all-extras --group test --no-group dev`, then
  `PYTHON_GIL=0 /tmp/venv-3.14t/bin/python -m pytest <file>`.
- `tests/test_fsm/storage/test_storages.py::TestStorages` also runs on `MinimalStorage` (`tests/conftest.py`), a
  storage with only the abstract `BaseStorage` methods: a new non-abstract `BaseStorage` method needs a fallback that
  passes there, and a new shared case must not rely on a built-in storage's extras.

- Redis storage (F-06): `tests/test_fsm/storage/test_redis.py` counts round trips by wrapping
  `AbstractConnection.send_packed_command` (warm the client first: a new connection's handshake is a send too).
  `--redis-cluster redis://<node>` runs the cluster test, which CI skips; for a local cluster, run three
  `redis-server --cluster-enabled yes` in one container (1:1 port mapping) and `redis-cli --cluster create`. redis-py
  7.4's `RedisCluster` itself emits a `lib_name` `DeprecationWarning`, so that test filters it. The single-loop
  binding (PD-09) is per client (`_CLIENT_LOOPS`), shared with `create_isolation()`, and released by `close()`.
  Never point `--redis` at a server you don't own: the fixture runs `flushdb()`.

`MockedSession` builds the JSON wire envelope and runs it through `BaseSession.check_response`, so unit tests keep
exercising the real error mapping (`TelegramBadRequest`, `TelegramRetryAfter`, ...). Its model-layer dependencies are
the `_wire_default` helper and `bot_full_info` (`model_fields`). `tests/mocked_bot.py` must not mention `pydantic`
at all, not even in a comment: a guard test (`tests/test_mocked_bot.py`) greps the source.

## Changelog rules (CI-gated)

- Add `CHANGES/<issue-or-pr>.<category>.rst` unless PR has `skip news` label.
- Valid categories: `feature`, `bugfix`, `doc`, `removal`, `misc`.
- Changelog text must describe user-visible behavior changes, not process/org details.
- Do not edit `CHANGES.rst` directly for regular PRs.

## Bot API/codegen workflow (critical)

`aiogram` API layers are generated. For Bot API related work:

- Prefer editing generator inputs (`.butcher/**/*.yml`, aliases, templates) instead of hand-editing generated code.
- Do not manually edit `.butcher/**/entity.json` (parser/codegen will overwrite it).
- For new shortcuts, add alias/config in `.butcher` and regenerate.
- Regeneration flow:

```bash
uv run butcher parse
uv run butcher refresh
uv run butcher apply all
```

- `butcher` is not a dependency of this project (`uv run butcher` only works once it is installed): it is the
  separate [aiogram/butcher](https://github.com/aiogram/butcher) repo. Install it into its own
  environment and run it from this repository root (`python -m butcher.shell.main apply all`).
  A fix that needs new generator behaviour lands in butcher first, then in `.butcher` config here.
  The build commands are in `.claude/skills/bot-api-bump/SKILL.md`, step 1.
- butcher formats with black, the repository with ruff, so raw `apply all` output differs from the
  committed files. Run `ruff check --fix aiogram/types aiogram/methods` (import order) and
  `ruff format aiogram` afterwards; on a clean tree that sequence yields an empty `git diff`, which
  is the check that a `.butcher` change survives regeneration.

For maintainers preparing an API/version bump only:

```bash
make update-api args=patch
```

`make update-api args=...` also runs version bump scripts and updates version-related files
(`aiogram/__meta__.py`, `README.rst`, `docs/index.rst`).

After regeneration, run lint/type/tests again.

## Maintainer review signals (recent PRs)

These patterns repeatedly appeared in maintainer feedback and should be treated as hard constraints:

- Keep generation path consistent: shortcuts/features should be added through `.butcher` config + generation, not ad-hoc manual edits.
- Keep test style consistent with existing suite; avoid introducing new dependencies for small tests.
- Preserve framework contracts (e.g., dispatcher/workflow data passed to startup/shutdown callbacks).
- When fixing generated API metadata/docs, update the source mapping in `.butcher` so future regenerations keep the fix.
- Pytest runs with `filterwarnings = ["error", ...]`: a new `warnings.warn(...)` in library code (e.g. a
  `DeprecationWarning`) fails every existing test that reaches it. Find those tests first, then either stop
  them from triggering it or assert it with `pytest.warns`.
- A deprecation warning reached through several public entry points (a method, `__call__`, a decorator) needs
  the same stack depth on each, or Python's default filters drop it: route them through one private function
  with a fixed `stacklevel`, and test `record[0].filename == __file__` for every form (D-06).

## Benchmark corpus (`benchmarks/corpus/`)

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

## Differential harness (`differential/`)

- `uv run python -m differential run --kind <smoke|model|request|routing> --left <side> --right <side> [--poison right]` compares two aiogram installs case by case; concepts, manifest schema and how to add an approved difference are in `differential/README.md`. Dev tooling: excluded from the sdist, never imported by `aiogram`.
- A new top-level dev directory is linted only if it is added to the Makefile `lint` paths and the pre-commit ruff `files` regex, and shipped unless it is in the hatch sdist `exclude`; `differential/` is in all three.
- Side scripts (`differential/sides/<adapter>/<kind>.py`) run under `python -I` in their own venv: stdlib + aiogram (and its runtime dependencies, such as pydantic) only, `differential/trace.py` (and `wire.py`, its sibling) loaded by path. Do not import other repository code from them.
- Side venvs live in the gitignored `.differential/`; `pypi:`/`git:` venvs are reused, so delete it to pick up a new release.
- `differential/sides/aiogram3/` is the 3.x reference and keeps 3.x APIs that 4.x deprecates: where the side uses
  one, silence that one warning at the call (`warnings.catch_warnings()`) and add a commented `type: ignore` rather
  than port the side; `tests/test_differential_*.py` run it in-process against this checkout (D-06, AG4062).
- A manifest entry without `when` is active in 3.x-vs-3.x runs too; list it in `THREE_X_ENTRIES` of `tests/test_differential_framework.py`, which otherwise requires `when = "aiogram4"`.
- A probe compared against `pypi:aiogram<4` must not record every optional field (`model_dump()` / `model_dump_json()`
  with their `None`s): after a Bot API bump the tree has fields the release lacks, and the weekly run fails until the
  next release. Record `exclude_unset` / `exclude_none` dumps, or strip the nulls. A new corpus input of kind `update`
  needs an access list in `differential/manifests/model.access.toml` (`tests/test_differential_model.py`).
- A comparator decides on what the left side (the 3.x reference) records in `meta`, never on "what the right side
  did". The routing side puts its reference facts there (surviving candidates, raise paths, same-case
  registrations), and that is how its comparators stay narrow. A record matches one manifest entry, so a difference
  that holds everywhere (D12, D34, D111) is applied inside every comparator of the kind, not by a second entry.
- A concurrent routing case (`group`) must not depend on thread timing: a sync filter hops to `asyncio.to_thread`,
  so use `command` (async) filters there.
- A dev-4.x tree still reports a 3.x `__version__`, so both sides get the `aiogram3` adapter and the
  `when = "aiogram4"` entries stay inert. The routing kind therefore runs only for dev-3.x (E-01 already
  removed the D12 keys), and `tests/test_differential_routing.py` skips the checks that need a 3.x record there.
  With the compiled dispatch table (E-02, `aiogram/dispatcher/table.py`) a router or handler registered while an
  update runs applies from the next update (D114), so the late-registration checks there key on `COMPILED`, not on
  `ON_4X`. Run the routing kind on dev-4.x by hand with `--adapter-right aiogram4` to activate the 4.0 entries;
  only the D48 entries still mismatch there (24, the `routing.errors.*` cases) until E-11 lands.
- Sync filters on dev-4.x (E-07): `compile_table` turns each `FilterObject` into a `Step` (`dispatcher/table.py`), choosing
  inline or thread from `Dispatcher.sync_filters` and the `inline()` / `blocking()` marker (`aiogram/filters/execution.py`).
  Only filters registered on a handler or observer are compiled: a sync filter nested in `and_f` / `or_f` / `invert_f`
  still goes through `FilterObject.call` (a thread unless marked `inline()`). The D36 overwrite warning dedupes on the
  `FilterObject` (`warned_keys`), not on the `Step`, because every recompile builds new `Step`s.
- Routing snapshot (E-03, `aiogram/dispatcher/snapshot.py`): `feed_update` reuses the `DispatchTable` cached in
  `dp._snapshot` until the process-wide topology epoch moves. A new routing-relevant mutable attribute on a router or
  dispatcher is an `EpochList` / `EpochDict` or calls `touch(owner)` after it changes, or the cache goes stale
  silently; add it to `mutations()` in `tests/test_dispatcher/test_snapshot.py`. A test that builds a
  `SnapshotHolder` closes it (the `holders` fixture), or later mutations in the same process warn.
  Another plan's per-snapshot data goes through `register_snapshot_capture(name, fn(dp, table))` (`captures[name]`).
- Dispatch on dev-4.x: a router's outer middlewares for an event type run only if its subtree has a handler for that
  type (D111): a test that puts an outer middleware on a router also registers a handler there.
- Router graph on dev-4.x (E-04): a router may have several parents, so code that walks up the tree reads the
  compiled path (`RouterFrame.parent`), never `parent_router` / `chain_head`, which raise for a shared router.
  `data["handler"]` is a per-path copy of the registered `HandlerObject` (router flags merged): compare
  `.callback`, not identity; tests that read flags off `observer.handlers[...]` see only the handler's own.
  Child-to-parent links are weak, because a module-level router meets a fresh `Dispatcher` per test: a new
  back-reference from a shared object to its owner needs a leak test (`weakref` + `gc.collect()`).
- Router middlewares (E-06) take one `MiddlewareContext` (`async def m(ctx)`, `await ctx.next()`); a test calls one
  directly as `await m(MiddlewareContext(event, data, terminal))`. A 3.x `(handler, event, data)` middleware still
  runs, through an adapter, but warns AG4072 at registration, which fails under `filterwarnings = error`: write test
  middlewares on the protocol. Anchors (`before=` / `after=`) resolve in `compile_table` and in
  `Dispatcher.emit_startup`; the resolver (`aiogram/utils/_middleware_order.py`) is shared with the session manager
  and stays stdlib-only.
- Flag specs (E-10): the `@flag_spec` registry (`aiogram.dispatcher.flags._SPECS`) is process-wide and starts validating
  `flags.<name>(...)` everywhere once a name is registered, so a test that defines a spec restores the registry in a
  fixture (`tests/test_flags/test_spec.py`) and avoids names other tests use as plain flags.
- `Dispatcher(**kwargs)` becomes `workflow_data`, so a new named `Dispatcher` parameter changes what an existing
  keyword meant (`flags=`, E-04): it needs a migration-registry entry.

## 4.0 planning tree (`v4/`)

- `v4/research/` and `v4/plans/` hold the aiogram 4.0 research and plans; `v4/plans/README.md` is the index and
  holds the `dev-3.x` → `dev-4.x` sync policy. `v4/` is excluded from the sdist (`pyproject.toml`).
- The repository is public: never add text to `v4/` that names or describes an unreleased security fix. Plans for
  such fixes stay out of the tree (listed as "(held back)" in the indexes) until the fix is released.
- The pre-commit `end-of-file-fixer` strips trailing blank lines from copied plan files; that is expected.
- A plan that defines an API other plans consume (F-08's converter core for F-09 / F-11 / F-12) starts with a design
  the owner approves (API sketch, layout, open questions) before any code: F-08's first implementation was redone.
- Plans were written before the A-04 corpus was final. A plan's claim about a fixture (which types it holds, which
  fields are set, which router id exists) is checked against `benchmarks/corpus/` before anything builds on it:
  decode the fixture with the 3.x models and walk the tree. B-00 found its type list, access path and router id
  wrong that way.

## Native extension (`dev-4.x`)

- The build backend is maturin: `crates/aiogram-core` builds `aiogram._core`, so `uv sync` needs `rustup`
  (`rust-toolchain.toml` pins the toolchain). `uv run` rebuilds it (release profile) when a `*.rs` or `Cargo.toml`
  under `crates/aiogram-core`, the workspace `Cargo.toml`, `Cargo.lock` or `.cargo/config.toml` changes; `make dev`
  installs a fast debug build, `make bench` a release one (then runs the benchmark cases). Nothing on the 3.x
  import path loads `_core` (`tests/test_core/test_build.py` checks it).
- Rust checks: `cargo fmt --all --check`, `cargo clippy --workspace --all-targets -- -D warnings` (`unwrap`,
  `expect`, `panic!`, `todo!`, `unimplemented!` are denied), `cargo test --workspace`. `make lint` runs fmt and
  clippy too (`lint-rust`; CI runs `lint-python` in Lint and `lint-rust` in Rust).
- CI (`.github/workflows/tests.yml`, structure in its header): `build-wheels` builds one release wheel per leg, cached
  on the hash of the extension's inputs, and the other jobs copy only `aiogram/_core.*` out of it into the checkout
  (`scripts/ci_use_wheel.py`), never `pip install` it: the cached wheel's Python files are stale on a Python-only
  PR. A new input of the extension goes into that cache key and into `[tool.uv] cache-keys` together; a new
  Rust-side path into the `RUST` pattern of the `plan` job. PRs run a reduced leg set, push to `dev-4.x` the full
  matrix; a `schedule` trigger does not fire on `dev-4.x` (not the default branch).
- Rust coverage locally: `source <(cargo llvm-cov show-env --sh)`, `cargo test --workspace`, `make dev`, `uv run
  pytest`, `cargo llvm-cov report` (what the CI Rust job runs). The instrumentation goes through a rustc wrapper
  that cargo's fingerprint does not see, so a later plain `make dev` keeps the instrumented build (it writes
  `default_*.profraw` files): `cargo clean -p aiogram-core -p butcher -p xtask` afterwards. The same holds the
  other way: run that clean before the instrumented `make dev` too, or it reuses the plain build and the report
  shows every Python-reached line of `_core` as uncovered (`nm aiogram/_core*.so | grep llvm_profile` is empty).
  `codecov/patch` and `codecov/project/rust` gate on that report (`/src/generated/` excluded). A `const fn` called
  only in const context, such as a field-table constructor, never runs and counts as uncovered, so give it one
  runtime call in a test. Every `#[pymethods]` line reads as missed (pyo3 0.30 spans its never-counted
  `__pymethod_get_*` getter wrapper there), so a small diff with new `#[pymethods]` blocks needs the `codecov.yaml`
  patch `threshold` (1%); the code inside the block is counted normally.
- `clippy.toml`'s `allow-*-in-tests` covers `#[test]` functions and `#[cfg(test)]` modules only. Helpers in an
  integration test crate (`crates/*/tests/*.rs`) need `#![allow(clippy::unwrap_used)]` at the top of the file.
- The version lives in `aiogram/__meta__.py` and is copied, static, into `pyproject.toml` and
  `crates/aiogram-core/Cargo.toml`. Only change it with `make bump`: it writes both copies and refreshes
  `Cargo.lock` and `uv.lock` (`uv sync --locked` fails otherwise). `test_build.py` asserts they match.
  Pre-releases are `X.Y.ZaN` / `bN` / `rcN`: the crate gets the semver form (`4.0.0-alpha.1`, which `build.rs`
  turns back for `_core.__version__`) and pyproject the matching `Development Status` classifier.
- `import aiogram` first runs `aiogram/_native.py`: a `find_spec` lookup (no load) that raises an `ImportError`
  naming the interpreter tag when no `_core` extension fits. A stub-only `aiogram/_core/` resolves as a
  namespace package, so without a built `.so` (`make dev`) nothing imports.
- `tests/test_packaging/` checks built artifacts and is skipped unless `AIOGRAM_DIST_DIR` points at a directory
  with one wheel and one sdist (`maturin build --release -o <dir>`, `maturin sdist -o <dir>`); CI: `packaging`
  in `tests.yml`. The sdist's top-level set is exact: a new top-level file maturin packs fails it. The sdist
  ships no `rust-toolchain.toml` (rustup would force that toolchain on every source build); its `Cargo.lock`
  still lists the dev crates, so cargo commands on an unpacked sdist cannot use `--locked`.
- `tests/typing/` holds mypy-only `assert_type` files, never collected by pytest; run them with `make typing`.
- The stubs are hand-written (PD-36): `aiogram/_core/__init__.pyi` for the root (`__version__`, `build_info`) and
  one `aiogram/_core/<name>.pyi` per native submodule. The directory holds stubs only (no `.py`); the `.so` beside
  it wins at import. After changing the `_core` surface, update the stubs and run `make stubtest` (also part of
  `make lint`); stubtest needs the built extension and walks every submodule stub on its own.
- A new native group = one Rust `mod` with `pub fn register(&Bound<PyModule>)` + one
  `register_submodule(m, "<name>", <name>::register)` line in `lib.rs` + one `aiogram/_core/<name>.pyi` (with
  `__all__`, and `from . import <name> as <name>` in `__init__.pyi`). Its classes get
  `#[pyclass(module = "aiogram._core.<name>")]`, unless they claim a public module (the B-05 views:
  `aiogram.types`; list it in `PUBLIC_HOMES` in `test_build.py`). Nothing else: `test_build.py` derives the
  submodule list from the stub files and imports each in a fresh process. Consumers import names directly
  (`from aiogram._core.<name> import X`); the root holds no flat aliases.
- Converter core (PD-36, F-08 plan-10): `aiogram/utils/converters.py` is the public, stdlib-only declaration API
  (`field`, `Key`, `Discriminator`, `Converter`, ready-made converters, `ConversionError`); `aiogram/utils/_converters.py`
  resolves annotations and holds `ModelBase`; `crates/aiogram-core/src/conv/` does every conversion. `import aiogram`
  must not import `_converters` (it loads `_core`); `tests/test_core/test_build.py` checks it.
  - The Python -> Rust interface is the typed constructors in `conv/ir.rs` (`Kind`, `Field`, `KindCell`) and
    `ModelCore`, declared in `aiogram/_core/conv.pyi`. Rust never reads resolver attributes by name. A new kind needs a
    constructor (and its stub), a `Data` variant, and its arm in `json/load.rs`, `json/parse.rs`, `json/dump.rs`,
    `json/write.rs`, `check.rs` and `flat/` (or a "no flat form" there).
  - Errors stay Rust `Line`s until `errors::materialize` builds one `ConversionError`; message text and locs are
    checked by the contract suite (`tests/test_utils/test_converters.py`), so change both together.
  - `conv/native/` is pure Rust, tested against CPython-generated vectors; keep it free of the Python API.
  - Rebuild before testing a crate change (`make dev`, then `uv run --no-sync pytest`): a stale `_core.*.so` makes
    tests fail, crash or pass for the wrong reason.
  - A build outside the worktree (a scratch copy, an older commit from `git archive`) goes through
    `maturin build -i <python>` and the wheel's `_core*.so`: a plain `cargo build` cdylib segfaults at import.
  - The JSON `load` is strict: it rejects a `datetime`, `Decimal` or model *object* where it expects the JSON
    form. Typed FSM data (F-09, `aiogram/fsm/data/`) therefore has two adapter modes: `"json"` and `"python"`
    (MemoryStorage, `BaseStorage.stores_objects`: values kept as objects; a read turns them into the JSON
    form with `dump_fields` and runs the JSON `load`, so `init=False` / `__post_init__` behave as on
    Redis). A new adapter or storage implements both; the storage parity tests are in
    `tests/test_fsm/test_data.py` (dict-backed Redis / Mongo fakes). `aiogram/fsm/context.py` imports
    `aiogram.fsm.data` only inside methods: it is on the `import aiogram` path.
- Decode core of the Telegram types (B-03): `crates/aiogram-core/src/decode/`, pure Rust with no Python surface.
  `decode/tests/types.rs` holds hand-written types in the shape B-04 writes and C-18 emits. The corpus tests read
  `benchmarks/corpus/wire/<id>.json` from disk. jiter checks `\u` escapes even in skipped values (`known_skip`), so a
  lone surrogate anywhere in the input is a decode error, not only in decoded strings.
- B-14 on top of it:
  - unions (`decode/union.rs`), the depth guard in `Decode::decode` (128 objects, stacker re-entry), the
    `Unknown…` hook (`Cursor::report`, `decode/seen.rs`) and the envelope / `getUpdates` entry points
    (`decode/envelope.rs`);
  - jiter's `known_skip` also stops at 200 nested levels relative to where it starts. A failure path that must find
    a value's end after jiter failed (a batch element, an absorbed union member) uses `decode/scan.rs`, which checks
    only strings and bracket balance;
  - a `\uXXXX` escape typed into an agent's tool call can arrive decoded in the written file: build such test
    input at runtime (`format!("{}u0075", '\\')`) and grep the file afterwards.
- Spike types (B-04): `crates/aiogram-core/src/generated/{types,unions,enums}/`, hand-written in the shape C-18 /
  C-19 emit (PD-30), so a change there is a change to C-18's golden reference.
  - Files hold only data and trait impls, and `decode/tests/spike.rs` greps them for any other `fn` or an inherent
    `impl`. A helper goes into `*_ext.rs` (B-10), a class-independent one into `decode/`.
  - Out-of-set fields are `Kind::Opaque` raw ranges. Wide types (`Message`, `Update`) keep their non-hot fields in a
    cold vec sorted by id: read them with `cold_get(&m.cold, message_field::X)`. `Update` keeps every update type
    there, so `decode::event` (the first entry, else the first unknown key) is `event_type` / `event`.
  - Every table is in `generated::TABLES`. A new type is added there, or the reserved-name (D109) and table checks
    skip it.
- Python views (B-05): `crates/aiogram-core/src/views/`, hand-written (not a C-18 golden).
  - A view is `View<T>`: a `Node<T>` (the document's `Arc<Doc>` plus a pointer into its immutable tree), the bot and
    a sparse cache of `PySlot`s (`AtomicPtr`, compare-and-set publish). A slot exists per set bit of
    `present & CACHED`, so a getter's field id must be its table id. `tests/test_core/test_views.py` reads every
    getter of a kitchen-sink update and compares each with the 3.x pydantic model, which catches a wrong id.
  - `views/types/message.rs` (123 getters) was written once by a script over the `MESSAGE` table and is
    maintained by hand now. Don't put a macro call inside a `#[pymethods]` block: pyo3 reads the block before
    the macro expands, so the getters it would produce are missing.
  - pyo3 0.30 facts measured there: `__getattr__` costs every attribute hit about 3.5 ns (it replaces
    `tp_getattro`); `freelist` reuses an object without `PyObject_GC_Track`, so a GC class must not use it (a
    cycle through a reused view leaks; `test_build.py` rejects `freelist` in the crate); `gc.get_referents(obj)` lists the heap type first.
  - Calling `tp_clear` from a test goes through `ctypes.PYFUNCTYPE`: `CFUNCTYPE` releases the GIL, and the clear
    then segfaults.
- Value semantics (B-06): every view `extends` the zero-size `TelegramObject` (`views/model.rs`), which holds
  `to_json` / `to_dict` / `from_*` / `replace` / `==` / `hash` / `repr` / pickle once. A class finds its vtable
  (`Model`: table + child graph `kids` + `consts`) through the `_aiogram_model` capsule. A new view class goes
  through `view!` (model, `kids`, `consts`, `sig`) and into `types::MODELS`, or `_load` cannot unpickle it.
  - Constructor, `from_dict` and `replace` write canonical JSON (`views/encode.rs` → `views/canon.rs`) and
    decode it with the B-03 decoder: a validation rule belongs in the decoder, not in the encoder.
  - `None` unsets a field, except on a field listed in `bot_defaults` of `view!` (`Model::bot_defaults`): there it
    is a `null` member, kept by the canonical walk, so it shows in `to_json` / `==` / `hash` and cancels the bot
    default in the encoder, as in 3.x; `Default(...)` unsets it. A type that gains a bot default gets the list entry.
  - `text_signature` literals (`...` for a `Default(...)` default, `**extras`) and the stub `__new__` lines were
    generated once from the tables and are maintained by hand; `make stubtest` compares the two.
  - The classes claim `aiogram.types` (PD-03), where 3.x pydantic classes still live, so pickling a class by
    reference fails: `__reduce__` goes through `aiogram._core.views._load` until C-18 / I-17 wire them.
- Bound views (B-07, D103): `TelegramObject.as_(bot)` builds a new view through the `Model.rebind` vtable entry
  (`ViewClass::rebind`, hand-written for `Update`): same `Node`, empty cache, the new bot; the object itself when
  `bot is obj.bot`. A path that builds an instance of a view class (B-08's subclass instantiation) covers `rebind`
  too, or `as_` drops the class. The R02 gate test name is pinned in `gate.toml`.
- Subclassing (B-08): every view class is `subclass`; a Bot API base is a zero-size pyclass between
  `TelegramObject` and the type (`extends = <base>` in `view!`, `impl Parent`), a secondary base an ABC that
  `register`s the type (D83). Every object goes through `model::instantiate`, the one `unsafe` call of pyo3's
  `tp_new_impl` (a Python subclass without its `__new__` / `__init__`): never `Bound::new` a view directly, or
  `_core.registry` and the subclass of `from_json` / `replace` / pickle / copy are skipped.
  - The registry is process-wide (one `AtomicPtr` slot per `Model`): a test that registers restores it with
    `register(cls, cls)` in a fixture (`tests/test_core/test_registry.py`), a bench case with `ctx.on_close`.
  - A subclassable pyclass needs `@disjoint_base` in the stub instead of `@final`, or stubtest fails.
- Type helpers (D11, B-10): `views/types/<type>_ext.rs`, one `#[pymethods] impl Py<Type>` block each
  (pyo3 `multiple-pymethods`), with a sibling `<type>_ext.pyi` class stub whose body is copied verbatim into
  `aiogram/_core/views.pyi` (`tests/test_core/test_views_ext.py` checks it; C-14 automates the merge). A helper
  shared by several ext files goes into `views/` (`views/html.rs`), not into another `*_ext.rs`.
  - pyo3 rejects a collision only by Rust name (E0592; `tests/ext_collision.rs` builds a `cfg(aiogram_ext_collision)`
    probe). A renamed member (`#[getter(x)]`, `name = "x"`) compiles and silently replaces the generated one, so ext
    files never rename, and `test_build.py` fails on a Python name defined twice for one class.
  - `tests/test_packaging/test_wheel_typing.py` runs mypy on `tests/typing/test_views_ext.py` against the wheel
    installed in a temp venv, outside the checkout (the dev `.venv` would resolve the checkout's stubs).
  - The bench `materialise` hook reads every getset descriptor of a view: a new computed ext getter goes into
    `DERIVED` in `benchmarks/adapters/aiogram4.py`, or it runs inside a frozen gate workload.
- Methods and the encoder (B-09):
  - a method is data, a `MethodTable` in `generated/methods/<method>.rs` plus one `method!` call;
  - `crates/aiogram-core/src/methods/` validates the kwargs and builds the frozen pyclass;
  - `crates/aiogram-core/src/encoder/` (`aiogram._core.encoder`) walks the result: `value.rs` is the shared writer,
    `defaults.rs` holds the `Defaults` snapshot and the per-type nested `Default` table.

  The rules that come with them:
  - a new method class goes into `methods::data_of`, or `encode` rejects it;
  - the `spike.rs` guard counts the files under `generated/`;
  - the encoder holds no Rust lock while Python runs. The D99 "warned" set is the only lock, and it is released before
    `warnings.warn`. `tests/test_core/test_encoder_reentry.py` hangs if a lock is held across the render call, so
    run it with `-o faulthandler_timeout=30 -o faulthandler_exit_on_timeout=true` when you touch that path;
  - D99 warns once per process for each `(method, name)`, recorded only after the warning was shown and the method
    built (an `error` filter or a failed call warns again). A test that asserts the warning uses a unique keyword name.
  - the 3x-09 JSON body exists only on the baseline tag. `tests/test_core/test_encoder_differential.py` keeps a copy
    of the tag's `_build_json_body` as its oracle; its approved differences are in `APPROVED` (top-level keys).
- The A-02 link-check script (in `v4/plans/A-contracts/A-02-apply-resolutions.md`, *Validation*) reports 9 known
  broken links in files no plan may edit: `v4/research/codex-review.md` (`../../../aiogram/...`) and
  `v4/plans/_TEMPLATE.md` (paths relative to a story folder). Any other hit is yours.
- A public plan's checklist may still point at work that belongs to a held-back plan. Skip such an item rather than
  paraphrasing it, and keep the *Notes* entry neutral ("left to the owner"); explain it only in the private report.
- `aiogram/_migration/registry.toml` is the migration registry (PD-13), plain data that is never imported. Its ids are
  append-only and sorted, and each kind stays in its PD-33 block: on `dev-3.x`, new hand-written entries go in
  AG4700–AG4799 and generated `api-ledger` entries in AG4800–AG4999. AG4001–AG4699 are allocated on `dev-4.x`
  only. The schema is documented in the file header, and `tests/test_migration_registry.py` enforces it.

## Butcher (`dev-4.x`)

- The 4.x generator is the pure-Rust `crates/butcher` (no pyo3), run as `cargo xtask butcher <cmd>`; the Python
  `.butcher/` flow above is 3.x only. `butcher/` holds its committed data: `snapshots/<api_version>/` (current API
  version only, git history is the archive), `overlay/`, `ledger.toml`.
- The IR (`crates/butcher/src/ir.rs`) is the contract of every C plan. It only grows by optional fields (`Option` /
  `Vec`, omitted when empty; or a `bool` that defaults to and is omitted when `false`, as `Step.chain` and
  `Header.preview`), so older snapshots still load; a rename or removal regenerates the committed
  snapshots in the same PR. Files under `butcher/` are compared byte for byte (`.gitattributes` keeps them LF).
- `sources/errors.rs` (C-05) turns `errors.json` into `ir.errors.json`. Its templates overlap (`entity %s` matches the longer
  entity messages), so a lookup is the exact message first, then the matching template with the longest literal
  (`literal_len`). The live check is `BUTCHER_LIVE=1 cargo test -p butcher errors_counts -- --ignored`; it pins the
  message and template counts of the current file, so a routine Telegram addition fails it until the numbers are updated.
- `sources/html.rs` (C-03) ports the legacy HTML parser; every rule id is listed in its module doc. Telegram edits the
  live page between releases (wording that moves a return-type regex too), so the legacy parity test runs on the exact
  page legacy parsed: a raw Web Archive copy (`web.archive.org/web/<timestamp>id_/<url>`) whose URL and sha256 are in
  `tests/fixtures/html/legacy-10.5.json`. Fetch it with `cargo xtask butcher fetch --html <url>`, then
  `BUTCHER_LIVE=1 cargo test -p butcher html_parity -- --ignored`. Mutation check: dropping any rule fails `--test html`.
- `sources/openapi.rs` (C-04) reads `api.json` into `ir.openapi.json`; its module doc lists the mapping, the direction
  roots and the facts it drops with a warning. The workspace `serde_json` has no `preserve_order` (`Value` sorts keys),
  so the adapter parses into its own order-keeping `Node`: don't enable the feature, it would unify into
  `aiogram-core`. `openapi_counts` pins its counts on a Web Archive copy of 10.4 (URL and sha256 in
  `tests/openapi.rs`): `cargo xtask butcher fetch --openapi <url>`, then
  `BUTCHER_LIVE=1 cargo test -p butcher openapi_counts -- --ignored`. A raw `id_` copy is served gzip-compressed:
  plain `curl` needs `--compressed` to match the sha256.
- `overlay/` (C-06): `Overlay::load` enforces the schema (`deny_unknown_fields`, no stray files), `Overlay::check` the
  references into the IR. Completeness rules (every method has `idempotent`, ...) are `butcher check`'s (C-23), not the
  loader's. Avoid `#[serde(untagged)]` in schemas loaded through `serde_path_to_error`: it replaces the inner
  "unknown field" error with "did not match any variant" (the fill value has a hand-written `Deserialize` instead).
- Fill-DSL (C-07, `src/dsl.rs`): `dsl::apply` resolves shortcut fills, guards and `events.toml` into `Ir.shortcuts` /
  `Ir.events`; grammar and rules in `butcher/overlay/README.md`. Paths use Python names (`names.toml`), steps store
  wire names. `tests/fixtures/dsl/` is the 3.x corpus (all 189 `aliases.yml` shortcuts); 3.x shared `ignore` anchors
  list params some target methods lack, which C-06's check rejects, so a translator drops them.
- `cargo test -p butcher <name>` filters by test name, not by file: `cargo test -p butcher overlay` skips most of
  `tests/overlay.rs`. Run a test file with `--test <file>`.
- A new workspace crate stays out of the sdist and the wheel: maturin rewrites the sdist's `members` to
  `crates/aiogram-core` and its path dependencies. Check with `uv build` (sdist, then a wheel built from it).

## CLI (`aiogram/cli/`, `dev-4.x`)

- `aiogram/cli/_spec.py` imports only the stdlib: the docs build loads it by path. A new built-in command goes
  there as a `register_<name>(subparsers)` in `BUILTINS`, with `set_defaults(func="module:attr")` (the handler module
  is imported only when the command runs) and `add_token_arguments` for a token. `tests/test_cli` builds the
  parser under `python -I` with no `aiogram` module loaded.
- `import aiogram` already loads `argparse` (`unittest.mock.sentinel` in `aiogram/dispatcher/event/bases.py`), so an
  import-cost test checks for `aiogram.cli` modules, not `argparse`.
- CI tests the checkout with `--no-install-project`: no `aiogram` console script and no `aiogram` dist-info. Tests
  check the `[project.scripts]` declaration and run `main` as the wrapper does, never the installed script;
  `runpy` on `aiogram.__main__` fails under pytest's import hook there, so use a `python -m aiogram` subprocess.

## Logging (`dev-4.x`)

- Framework loggers come only from `aiogram/loggers.py` (`loggers.<name>` or `loggers.get_logger("aiogram.x")`); the
  factory installs the record filters on each logger, because Python never runs an ancestor logger's filters for a
  child's records. `tests/test_loggers.py` fails on any `getLogger(` call elsewhere in `aiogram/`.
- `pytest --cov=aiogram.loggers` (a dotted single module) imports that module more than once; the factory replaces
  marked stale filters (`aiogram_framework_filter`), so a new framework filter needs the same marker.
- A test `logging.Handler` subclass must not set `self.lock`: `Handler.handle()` holds it around `emit()`, and a
  plain `threading.Lock` there deadlocks the test.
- Token masking has one pattern: `loggers._TOKEN_PATTERN` (H-02), also used by the CLI's `redact()`. It has no `\b`,
  because in `/bot123456:...` no word boundary comes before the id. It keeps `(?<!\d)`: without it, `\d{5,}` retries
  at every digit, and a long digit run with no colon takes quadratic time.
- A test that walks `logging.Logger.manager.loggerDict` runs in a subprocess. The pytest process holds `aiogram.*`
  loggers that other tests created with a plain `logging.getLogger`.

## Async generators and file IO

- File IO goes through `aiogram/utils/_fileio.py` (`iter_file`, `write_stream`): `asyncio.to_thread` with the open and
  the close shielded, so a cancellation never leaks a descriptor. Tests count open handles by wrapping `builtins.open`
  (`tests/test_utils/test_fileio.py`).
- A method that only forwards another async generator returns it (`def read(...)`) instead of re-yielding it:
  `shutdown_asyncgens()` finalizes a wrapper and the inner generator concurrently and raises
  `aclose(): asynchronous generator is already running`.
- `ruff check --fix` / `ruff format` over all of `tests/` rewrites unrelated files on this branch: pass the paths you touched.
- Downloads go through `BaseSession._download_stream()`, never `stream_content()` directly: it hands a
  `DownloadTimeout` only to overrides whose `timeout` default is one (or that forward `**kwargs`), and gives a 3.x
  `timeout: int` override the total plus one warning per class. A session in this repo or a test that overrides
  `stream_content` declares `timeout: DownloadTimeout | float = DEFAULT_DOWNLOAD_TIMEOUT`, or the warning fails the
  suite under `filterwarnings = error`.

## Developer design notes (`design/`)

- `design/testing-toolkit/` holds the architecture, invariants and decision log of `aiogram.test`. Read it before
  changing the toolkit, and update it in the same PR. Code cites decisions as "design decision TW-<n>".
- `design/` is excluded from the sdist and is not part of the Sphinx docs.

## Documentation work

For docs changes:

```bash
uv run --locked --extra docs sphinx-autobuild --watch aiogram/ --watch CHANGES.rst --watch README.rst docs/ docs/_build/
```

`sphinx-autobuild` is long-running by design.

Or quick build:

```bash
uv run --locked --extra docs bash -c 'cd docs && make html'
```

When removing a module, class or fixture, grep `openspec/specs/` and `.claude/` too: they name them and no test
checks them (F-07). `docs/locale/**/*.po` are generated translation catalogs: a removal leaves them as they are.

## PR quality checklist

Before requesting review:

1. Tests added/updated for behavior changes.
2. Local lint/type/tests pass.
3. Changelog fragment added (or `skip news` is justified).
4. If codegen-related: generated files and source config are both updated coherently.
5. PR body includes clear reproduction/validation steps.

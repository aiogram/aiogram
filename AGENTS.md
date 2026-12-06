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

- Moved to `benchmarks/AGENTS.md`: pinned corpus rules, `on_3x`, the B gate spec, real traces, the harness, `make bench` and RSS checks, the bench topology rule. Read it before touching `benchmarks/`, `tests/test_corpus_manifest.py` or `tests/test_core/test_gate_spec.py`.

## Differential harness (`differential/`)

- Moved to `differential/AGENTS.md`: harness commands, side scripts, manifests and comparators, routing-kind notes. Read it before touching `differential/` or `tests/test_differential_*.py`.
- Moved to `aiogram/dispatcher/AGENTS.md`: sync filters, the routing snapshot, dispatch and router-graph rules, router middlewares, flag specs, `Dispatcher(**kwargs)`. Read it before touching `aiogram/dispatcher/`, `aiogram/filters/` or their tests.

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
- Moved to `crates/aiogram-core/AGENTS.md`: converter core, decode core, spike types, Python views, value semantics, bound views, subclassing, type helpers, methods and the encoder. Read it before touching `crates/aiogram-core/` , `aiogram/utils/converters.py`, `aiogram/utils/_converters.py` or `aiogram/fsm/data/`.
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

- Moved to `crates/butcher/AGENTS.md`: the 4.x generator, IR, sources, overlay and fill-DSL notes. Read it before touching `crates/butcher/` or `butcher/`.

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

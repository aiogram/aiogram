# Differential harness (`differential/`)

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

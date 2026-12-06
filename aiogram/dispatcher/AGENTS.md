# Dispatcher, routing and filters (`aiogram/dispatcher/`, `dev-4.x`)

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

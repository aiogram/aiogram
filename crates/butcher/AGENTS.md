# Butcher (`crates/butcher`, `dev-4.x`)

- The 4.x generator is the pure-Rust `crates/butcher` (no pyo3), run as `cargo xtask butcher <cmd>`; the Python
  `.butcher/` flow (root `AGENTS.md`) is 3.x only. `butcher/` holds its committed data: `snapshots/<api_version>/` (current API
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
- Merge (C-08, `src/merge.rs`, module doc has the rules): `butcher build` merges when the schema's `api_version`
  equals the page's, else builds html-only on the previous snapshot. Every build writes `report.json` (disagreements
  with their class, `stale_pins`, `dangling`); a disagreement's `path` is its `[resolve]` key in `heuristics.toml`.
  Every report path must stay pinnable both ways with no dangling ref in the merged IR
  (`merge_every_disagreement_pins_both_ways`), and an html-only build on its own output must reproduce it byte for
  byte (`merge_html_only_rebuild_is_a_fixpoint`). Real-data check: the 10.4 page
  (`web.archive.org/web/20261122050110id_/https://core.telegram.org/bots/api`, sha256 `a4b4d089…`) with the C-04
  schema copy gives 190 disagreements; pinning them all `openapi`, then all `html`, must build.
- Resolve (C-09, `src/resolve.rs`, module doc has the passes): the merged IR plus the overlay -> the in-memory emit
  IR (`Emit`); nothing is written, `build` runs it as a check and emitters recompute it. `BASE_RESERVED` mirrors the
  base-class surface by hand: change both together. The live check on the C-08 real-data pair
  (`BUTCHER_LIVE=1 BUTCHER_CACHE=<cache> cargo test -p butcher resolve_counts -- --ignored`) pins 39 twins, the 16
  name collisions and the undiscriminated decoded unions; a real build needs their `names.toml` / `unions.toml`.
- Compat ledger (C-10, `src/ledger.rs`, module doc has the schema): each entry stores the last IR node as an
  externally tagged table (`definition = { field = ... }`), since no old snapshot survives; TOML has no null, so a
  definition holding a JSON `null` cannot be stored (`to_toml` fails). `ir.json` stays sources-only: emitters call
  `ledger::apply` (sets `deprecated`) before resolve, `build` only checks it on a clone. `diff` (`src/diff.rs`) appends
  `api-ledger` records to `registry.toml` as text, never re-serialising the file (its comments are the schema).
- `cargo test -p butcher <name>` filters by test name, not by file: `cargo test -p butcher overlay` skips most of
  `tests/overlay.rs`. Run a test file with `--test <file>`.
- A new workspace crate stays out of the sdist and the wheel: maturin rewrites the sdist's `members` to
  `crates/aiogram-core` and its path dependencies. Check with `uv build` (sdist, then a wheel built from it).

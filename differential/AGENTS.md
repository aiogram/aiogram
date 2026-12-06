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

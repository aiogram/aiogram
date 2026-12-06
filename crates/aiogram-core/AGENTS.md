# Native extension: converters, decode, views (`crates/aiogram-core`, `dev-4.x`)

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

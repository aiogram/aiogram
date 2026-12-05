import ast
import importlib.metadata
import importlib.util
import os
import re
import subprocess
import sys
import sysconfig
import tomllib
import types
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

import pytest

import aiogram
from aiogram import _core

ROOT = Path(__file__).parents[2]
FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
# the native submodules: one stub each beside aiogram/_core/__init__.pyi (AGENTS.md)
SUBMODULES = sorted(
    p.stem for p in (ROOT / "aiogram" / "_core").glob("*.pyi") if p.stem != "__init__"
)


def run_python(code: str) -> None:
    env = {key: value for key, value in os.environ.items() if key != "PYTHON_GIL"}
    subprocess.run([sys.executable, "-c", code], env=env, check=True)


def test_core_is_the_extension():
    # without a built .so the stub-only aiogram/_core/ directory imports as an empty namespace
    assert _core.__file__ is not None, "aiogram._core is not built for this interpreter"
    assert _core.__file__.endswith(tuple(EXTENSION_SUFFIXES))


def test_build_info():
    info = _core.build_info()
    assert set(info) == {"version", "pyo3_version", "profile", "lto", "target"}
    assert all(info.values())
    assert tuple(map(int, info["pyo3_version"].split(".")[:2])) >= (0, 30)
    assert info["profile"] in {"debug", "release"}
    if info["profile"] == "release":
        assert info["lto"] == "thin"


def load_bump_version() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("bump_version", ROOT / "scripts/bump_version.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bump_version = load_bump_version()


def test_versions_match():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    cargo = tomllib.loads((ROOT / "crates/aiogram-core/Cargo.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == aiogram.__version__
    assert cargo["package"]["version"] == bump_version.cargo_version(aiogram.__version__)
    assert importlib.metadata.version("aiogram") == aiogram.__version__
    assert _core.__version__ == aiogram.__version__
    assert _core.build_info()["version"] == aiogram.__version__


def test_development_status_matches_version():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    statuses = [
        c for c in pyproject["project"]["classifiers"] if c.startswith("Development Status")
    ]
    assert statuses == [bump_version.development_status(aiogram.__version__)]


@pytest.mark.parametrize(
    ("version", "cargo", "status"),
    [
        ("4.0.0", "4.0.0", "5 - Production/Stable"),
        ("4.0.0a1", "4.0.0-alpha.1", "3 - Alpha"),
        ("4.0.0b2", "4.0.0-beta.2", "4 - Beta"),
        ("4.0.0rc1", "4.0.0-rc.1", "4 - Beta"),
    ],
)
def test_bump_version_forms(version: str, cargo: str, status: str):
    assert bump_version.cargo_version(version) == cargo
    assert bump_version.development_status(version) == f"Development Status :: {status}"


@pytest.mark.parametrize(
    "version", ["4.0.0.dev1", "4.0.0.post1", "4.0.0+local", "4.0.0-alpha1", "1!4.0.0"]
)
def test_bump_version_rejects(version: str):
    with pytest.raises(ValueError, match="use X.Y.Z"):
        bump_version.parse(version)


def test_import_aiogram_does_not_load_core():
    run_python(
        "import sys, aiogram; "
        "assert 'aiogram._core' not in sys.modules; "
        "assert 'aiogram.utils._converters' not in sys.modules"
    )


def test_public_converters_module_does_not_load_core():
    # the declaration API (field, Key, Converter...) is stdlib-only (F-08 plan-10)
    run_python("import sys, aiogram.utils.converters; assert 'aiogram._core' not in sys.modules")


@pytest.mark.skipif(not FREE_THREADED, reason="needs a free-threaded build")
def test_gil_stays_disabled_without_python_gil_env():
    run_python("import sys, aiogram._core; assert not sys._is_gil_enabled()")


def stub_names(name: str) -> list[str]:
    """``__all__`` of the stub of ``aiogram._core.<name>``."""
    tree = ast.parse((ROOT / "aiogram" / "_core" / f"{name}.pyi").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name}.pyi has no __all__")


def test_submodules_match_stubs():
    registered = sorted(
        name for name, value in vars(_core).items() if isinstance(value, types.ModuleType)
    )
    assert registered == SUBMODULES
    assert SUBMODULES  # the glob found the stubs


# submodules whose classes claim a public module instead (B-05: the spike views are
# `aiogram.types` classes, its decode error an `aiogram.exceptions` one)
PUBLIC_HOMES = {
    "views": ("aiogram.types",),
    "decode": ("aiogram.exceptions",),
    "methods": ("aiogram.methods",),
}


@pytest.mark.parametrize("name", SUBMODULES)
def test_submodule_imports_in_fresh_process(name: str):
    names = stub_names(name)
    module = f"aiogram._core.{name}"
    homes = (module, *PUBLIC_HOMES.get(name, ()))
    run_python(
        f"import sys; from {module} import {', '.join(names)}; "
        f"m = sys.modules[{module!r}]; assert m.__name__ == {module!r}; "
        f"import importlib.util; assert importlib.util.find_spec({module!r}).name == {module!r}; "
        f"assert all(getattr(m, n).__module__ in {homes!r} for n in {names!r}); "
        f"assert not {FREE_THREADED} or not sys._is_gil_enabled()"
    )


def test_bump_from_pre_release_needs_explicit_version(tmp_path, monkeypatch: pytest.MonkeyPatch):
    meta = tmp_path / "__meta__.py"
    meta.write_text('__version__ = "4.0.0rc1"\n')
    monkeypatch.setattr(bump_version, "META", meta)
    with pytest.raises(ValueError, match="is a pre-release"):
        bump_version.bump_version("patch")


def test_no_freelist_on_core_classes():
    # pyo3 0.30 reuses a freelist object without `PyObject_GC_Track`: a cycle through a reused
    # instance of a GC class (any class with `__traverse__`) is never collected (B-05)
    hits = [
        f"{path.relative_to(ROOT)}:{n}"
        for path in (ROOT / "crates" / "aiogram-core" / "src").rglob("*.rs")
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "freelist" in line and not line.lstrip().startswith("//")
    ]
    assert hits == []


VIEWS = ROOT / "crates" / "aiogram-core" / "src" / "views"
# a Python name set by an attribute: `#[getter(x)]`, `#[setter(x)]`, `#[pyo3(name = "x")]`
RENAME = re.compile(
    r"#\[(?:getter|setter)\((?:r#)?(\w+)\)\]"
    # `name = "x"` at the top level of `#[pyo3(...)]`, not a default inside `signature = (...)`
    r'|#\[pyo3\((?:[^()\]"]|"[^"]*"|\([^)]*\))*?\bname\s*=\s*"(\w+)"'
)
# a `#[pymethods]` block, other attributes allowed before its `impl`
PYMETHODS = re.compile(r"#\[(?:pyo3::)?pymethods\](?:\s*#\[[^\]]*\])*\s*impl (\w+) ")


def _block(text: str, start: int, open_: str, close: str) -> str:
    """From the first ``open_`` at or after ``start`` to its matching ``close``."""
    # ponytail: bracket count, blind to brackets inside string literals; the scanned blocks
    # hold none unbalanced
    begin = text.index(open_, start)
    depth = 0
    for end in range(begin, len(text)):
        depth += (text[end] == open_) - (text[end] == close)
        if depth == 0:
            return text[begin : end + 1]
    raise AssertionError(f"unbalanced {open_!r} at {begin}")


def _members(block: str) -> list[str]:
    """Python names of the ``fn`` members in a ``#[pymethods]`` block."""
    names, renamed = [], None
    for line in block.splitlines():
        line = line.strip()
        if attr := RENAME.search(line):
            renamed = attr.group(1) or attr.group(2)
        elif fn := re.match(
            r"(?:pub(?:\([\w:]+\))?\s+)?(?:(?:const|async|unsafe)\s+)*fn\s+(?:r#)?(\w+)", line
        ):
            names.append(renamed or fn.group(1))
            renamed = None
    return names


def test_members_helper_reads_renames():
    assert _members("#[getter(first_name)]\nfn ext(&self)\n#[getter(r#type)]\nfn kind()") == [
        "first_name",
        "type",
    ]
    assert _members('#[pyo3(signature = (), name = "x")]\nfn y()\nfn r#z()') == ["x", "z"]
    assert _members('#[pyo3(signature = (name = "d"))]\nfn y()\npub(crate) async fn w()') == [
        "y",
        "w",
    ]
    assert PYMETHODS.findall(
        "#[pymethods]\n#[allow(x)]\nimpl PyA {\n#[pyo3::pymethods]\nimpl PyB {"
    ) == [
        "PyA",
        "PyB",
    ]


def test_ext_members_neither_rename_nor_shadow():
    # pyo3 multiple-pymethods fails compilation on a Rust-name collision only: a renamed ext
    # member (`#[getter(first_name)] fn other`) silently replaces the generated one (B-10)
    types_dir = VIEWS / "types"
    macro = (types_dir / "mod.rs").read_text(encoding="utf-8")
    shared = _members(_block(macro, macro.index("#[pyo3::pymethods]"), "{", "}"))
    assert {"raw", "raw_json", "__traverse__", "__clear__"} <= set(shared)
    names: dict[str, list[str]] = {}
    for path in sorted(types_dir.glob("*.rs")):
        text = path.read_text(encoding="utf-8")
        for view in re.finditer(r"view!\(\s*(\w+)\(", text):
            block = _block(text, view.start(), "(", ")")
            names.setdefault(view.group(1), []).extend(shared + _members(block))
        blocks = 0
        for ext in PYMETHODS.finditer(text):
            if text[: ext.start()].rstrip().endswith("#[cfg(aiogram_ext_collision)]"):
                continue  # the compile-fail probe of tests/ext_collision.rs
            block = _block(text, ext.end(), "{", "}")
            blocks += 1
            if path.stem.endswith("_ext"):
                assert not RENAME.search(block), f"{path.name}: an ext member renames itself"
            names.setdefault(ext.group(1), []).extend(_members(block))
        assert blocks or not path.stem.endswith("_ext"), f"{path.name}: no #[pymethods] block"
    shadowed = {cls: sorted({n for n in ns if ns.count(n) > 1}) for cls, ns in names.items()}
    assert {cls: dup for cls, dup in shadowed.items() if dup} == {}
    assert {"full_name", "mention_html"} <= set(names["PyUser"])
    assert "html_text" in names["PyMessage"]

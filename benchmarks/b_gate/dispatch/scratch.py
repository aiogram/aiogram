"""The A-06 tag's aiogram as the bench-only package ``aiogram_tag``, and the native shims (B-12).

``dev-4.x`` ships a different dispatcher (E-02 / E-03: the compiled routing snapshot), so the
native side of the dispatch workloads imports the tag's ``aiogram/`` under another name, next to
this tree's ``aiogram`` (which holds ``_core``). The copy is ``git archive`` of the tag's
``aiogram/`` with ``aiogram`` rewritten to ``aiogram_tag`` in imports and in ``"aiogram.``
string prefixes (module-name checks, loggers); nothing else in it changes. The tag's lock pins
magic-filter 1.0.x and dev-4.x 2.0 (E-08), so the copy gets the tag's version as
``magic_filter_tag`` (``uv pip install --target``, renamed the same way): the filters the
``F.text ==`` handlers resolve are then the 3.x side's. Both are built once per tag sha under the
gitignored ``.benchmarks/``.
"""

from __future__ import annotations

import importlib
import importlib.util
import io
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import types
import warnings
from abc import ABCMeta
from pathlib import Path
from typing import Any

from benchmarks.harness import load_gate

NAME = "aiogram_tag"
FILTERS = "magic_filter_tag"
REWRITE = 2  # bump when the rewrite rules change: it names the cached copy
_STRING = re.compile(r"""(["'])aiogram\.""")
_CHECKS = ("__instancecheck__", "__subclasscheck__")
_ORIGINAL: dict[type, dict[str, Any]] = {}  # metaclass -> its own checks before install_shims
# The tag's type checks a dispatch reaches (`Command.__call__`, `UserContextMiddleware.__call__`):
# their module global becomes ``(native class, tag class)``, so a native view passes on CPython's
# exact-type path, as a 4.x check against its own class does, instead of the ABC shim (D124).
_OWN_CLASS = (("filters.command", "Message"), ("dispatcher.middlewares.user_context", "Update"))
_GLOBALS: dict[tuple[str, str], Any] = {}  # (module, name) -> the tag's class before install_shims


def _rename(source: str, old: str, new: str) -> str:
    """``old`` -> ``new`` as the first name of every ``import`` / ``from`` statement."""
    pattern = rf"^(\s*)(from|import) {old}(?=[\s.,]|$)"
    return re.sub(pattern, rf"\1\2 {new}", source, flags=re.MULTILINE)


def _rewrite(source: str) -> str:
    """One module of the tag's aiogram."""
    source = _rename(_rename(source, "aiogram", NAME), "magic_filter", FILTERS)
    return _STRING.sub(rf"\1{NAME}.", source)


def _rewrite_tree(package: Path, rewrite: Any) -> None:
    for path in package.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if (rewritten := rewrite(source)) != source:
            path.write_text(rewritten, encoding="utf-8")


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True).stdout


def build(sha: str) -> Path:
    """``.benchmarks/scratch/<sha>-r<REWRITE>`` of the git checkout this side's ``aiogram`` comes
    from, holding the renamed packages. A ``compare`` side runs a copy of ``benchmarks/``
    elsewhere, and a ref's side an exported tree inside the checkout's ``.benchmarks/trees/``: the
    git top level of the package's directory covers both."""
    spec = importlib.util.find_spec("aiogram")
    assert spec is not None and spec.origin is not None
    repo = Path(_git(Path(spec.origin).parent, "rev-parse", "--show-toplevel").decode().strip())
    root = repo / ".benchmarks" / "scratch" / f"{sha}-r{REWRITE}"
    if not (root / ".complete").exists():  # ponytail: no lock, two concurrent first builds race
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        archive = _git(repo, "archive", "--format=tar", sha, "aiogram/")
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(root, filter="data")
        (root / "aiogram").rename(root / NAME)
        _rewrite_tree(root / NAME, _rewrite)
        lock = tomllib.loads(_git(repo, "show", f"{sha}:uv.lock").decode())
        (version,) = [p["version"] for p in lock["package"] if p["name"] == "magic-filter"]
        target = root / "deps"
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--no-deps", "--python", sys.executable]
            + ["--target", str(target)]
            + [f"magic-filter=={version}"],
            check=True,
        )
        (target / "magic_filter").rename(root / FILTERS)
        shutil.rmtree(target)
        _rewrite_tree(root / FILTERS, lambda s: _rename(s, "magic_filter", FILTERS))
        (root / ".complete").touch()
    return root


def load() -> types.ModuleType:
    """The tag's aiogram as ``aiogram_tag`` (imported once per process)."""
    if NAME in sys.modules:
        return sys.modules[NAME]
    sys.path.insert(0, str(build(load_gate()["baseline"]["commit"])))
    # D-04 dropped aiofiles from dev-4.x; the tag imports it at module level for file uploads and
    # downloads, which the dispatch workloads never reach
    if "aiofiles" not in sys.modules and importlib.util.find_spec("aiofiles") is None:
        sys.modules["aiofiles"] = types.ModuleType("aiofiles")
    return importlib.import_module(NAME)


def update_class(tag: types.ModuleType, views: types.ModuleType) -> type:
    """The native ``Update`` with the two properties the tag's ``Dispatcher._listen_update`` reads.

    The spike exposes the event type only through ``routing_keys()``. These properties follow the
    tag's ``Update.event_type`` / ``event`` (Python, an ``if`` chain over the update fields) on
    the typed spike fields, and fall back to ``routing_keys()`` for an opaque event type, whose
    field getter raises. Installed with the B-08 registry, so ``decode_update`` builds it.
    """
    lookup_error = tag.types.update.UpdateTypeLookupError

    class Update(views.Update):  # type: ignore[misc,name-defined]
        __slots__ = ()

        @property
        def event_type(self) -> str:
            if self.message is not None:
                return "message"
            if self.edited_message is not None:
                return "edited_message"
            if self.channel_post is not None:
                return "channel_post"
            if self.callback_query is not None:
                return "callback_query"
            if (kind := self.routing_keys().event_type) is None:
                msg = "Update does not contain any known event type."
                raise lookup_error(msg)
            return kind  # type: ignore[no-any-return]

        @property
        def event(self) -> Any:
            return getattr(self, self.event_type)

    return Update


def install_shims(tag: types.ModuleType, views: types.ModuleType) -> list[str]:
    """Make the tag's ``isinstance`` checks accept the native views; returns the shimmed names.

    pydantic >= 2.11 sets ``ModelMetaclass.__instancecheck__`` / ``__subclasscheck__`` to
    ``type``'s, so ``register()`` on a model has no effect: this restores ``ABCMeta``'s in this
    process (the native side only; the 3.x side of ``compare`` runs the tag unpatched). An exact
    type match never reaches ``__instancecheck__`` in CPython, so 3.x objects on this side pay it
    only on subclass checks (``InaccessibleMessage`` against a ``Message``). Then every native view
    class is registered on the tag's pydantic class of the same name, and the checks in
    ``_OWN_CLASS`` take the native class first (D124). :func:`remove_shims` puts pydantic's checks
    and the tag's globals back (the registrations stay, and are ignored again).
    """
    meta = type(tag.types.TelegramObject)
    _ORIGINAL.setdefault(meta, {k: vars(meta).get(k) for k in _CHECKS})
    for name in _CHECKS:
        setattr(meta, name, getattr(ABCMeta, name))
    shimmed = []
    for name in dir(views):
        native, twin = getattr(views, name), getattr(tag.types, name, None)
        if isinstance(native, type) and isinstance(twin, ABCMeta):
            with warnings.catch_warnings():  # pydantic warns that register() is unsupported
                warnings.simplefilter("ignore", UserWarning)
                twin.register(native)
            shimmed.append(name)
    for module_name, name in _OWN_CLASS:
        module = importlib.import_module(f"{tag.__name__}.{module_name}")
        tag_class = getattr(tag.types, name)  # what the module imported, whatever patched it since
        _GLOBALS[module_name, name] = tag_class
        setattr(module, name, (getattr(views, name), tag_class))
    return shimmed


def remove_shims(tag: types.ModuleType) -> None:
    meta = type(tag.types.TelegramObject)
    for name, original in _ORIGINAL.pop(meta, {}).items():
        if original is None:  # inherited (pydantic < 2.11: ABCMeta's already)
            delattr(meta, name)
        else:
            setattr(meta, name, original)
    for (module_name, name), original in _GLOBALS.items():
        setattr(importlib.import_module(f"{tag.__name__}.{module_name}"), name, original)
    _GLOBALS.clear()

"""The A-06 tag's aiogram as the bench-only package ``aiogram_tag``, and the native shims (B-12).

``dev-4.x`` ships a different dispatcher (E-02 / E-03: the compiled routing snapshot), so the
native side of the dispatch workloads imports the tag's ``aiogram/`` under another name, next to
this tree's ``aiogram`` (which holds ``_core``). The copy is ``git archive`` of the tag's
``aiogram/`` with ``aiogram`` rewritten to ``aiogram_tag`` in imports and in ``"aiogram.``
string prefixes (module-name checks, loggers); nothing else in it changes. It is built once per
tag sha under the gitignored ``.benchmarks/``.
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
import types
import warnings
from abc import ABCMeta
from pathlib import Path
from typing import Any

from benchmarks.harness import load_gate

NAME = "aiogram_tag"
_IMPORT = re.compile(r"^(\s*)(from|import) aiogram(?=[\s.])", re.MULTILINE)
_STRING = re.compile(r"""(["'])aiogram\.""")
_CHECKS = ("__instancecheck__", "__subclasscheck__")
_ORIGINAL: dict[type, dict[str, Any]] = {}  # metaclass -> its own checks before install_shims


def _rewrite(source: str) -> str:
    return _STRING.sub(rf"\1{NAME}.", _IMPORT.sub(rf"\1\2 {NAME}", source))


def build(sha: str) -> Path:
    """``.benchmarks/scratch/<sha>`` of the checkout this side's ``aiogram`` comes from (a
    ``compare`` side runs a copy of ``benchmarks/`` elsewhere), holding the renamed package."""
    spec = importlib.util.find_spec("aiogram")
    assert spec is not None and spec.origin is not None
    repo = Path(spec.origin).resolve().parents[1]
    root = repo / ".benchmarks" / "scratch" / sha
    if not (root / ".complete").exists():
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        archive = subprocess.run(
            ["git", "archive", "--format=tar", sha, "aiogram/"],
            cwd=repo,
            capture_output=True,
            check=True,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(root, filter="data")
        (root / "aiogram").rename(root / NAME)
        for path in (root / NAME).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if (rewritten := _rewrite(source)) != source:
                path.write_text(rewritten, encoding="utf-8")
        (root / ".complete").touch()
    return root


def load() -> types.ModuleType:
    """The tag's aiogram as ``aiogram_tag`` (imported once per process)."""
    if NAME in sys.modules:
        return sys.modules[NAME]
    sys.path.insert(0, str(build(load_gate()["baseline"]["commit"])))
    # D-04 dropped aiofiles from dev-4.x; the tag imports it at module level for file uploads and
    # downloads, which the dispatch workloads never reach
    if importlib.util.find_spec("aiofiles") is None:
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
    class is registered on the tag's pydantic class of the same name. :func:`remove_shims` puts
    pydantic's checks back (the registrations stay, and are ignored again).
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
    return shimmed


def remove_shims(tag: types.ModuleType) -> None:
    meta = type(tag.types.TelegramObject)
    for name, original in _ORIGINAL.pop(meta, {}).items():
        if original is None:  # inherited (pydantic < 2.11: ABCMeta's already)
            delattr(meta, name)
        else:
            setattr(meta, name, original)

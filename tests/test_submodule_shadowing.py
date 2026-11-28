"""A package must not re-export a name equal to one of its submodules.

``from .blocking import blocking`` in ``aiogram/filters/__init__.py`` replaces the
``aiogram.filters.blocking`` module attribute with the function, so
``import aiogram.filters.blocking as m`` and ``patch("aiogram.filters.blocking.X")`` break.
Name such a module differently (``_blocking.py``).
"""

import importlib
import pkgutil
import types

import aiogram


def test_no_submodule_is_shadowed():
    shadowed = []
    for info in pkgutil.walk_packages(aiogram.__path__, "aiogram."):
        try:
            importlib.import_module(info.name)
        except ImportError:  # pragma: no cover - optional extra missing
            continue
        parent, _, leaf = info.name.rpartition(".")
        if not isinstance(getattr(importlib.import_module(parent), leaf), types.ModuleType):
            shadowed.append(info.name)
    assert shadowed == []

"""Side adapters: cases call aiogram only through these, so a 4.0 adapter can sit beside 3.x.

``aiogram3`` is the 3.x adapter (A-05); ``aiogram4`` (B-02) re-exports it for the A-05 cases and
holds the native gate hooks. ``auto`` picks ``aiogram4`` when the side has ``aiogram._core``
(dev-4.x still reports a 3.x ``__version__``), else the version's major.
"""

from __future__ import annotations

import importlib
import importlib.util
from types import ModuleType


def load(name: str = "auto") -> ModuleType:
    if name == "auto":
        import aiogram

        if importlib.util.find_spec("aiogram._core") is not None:
            name = "aiogram4"
        else:
            name = f"aiogram{aiogram.__version__.split('.', 1)[0]}"
    return importlib.import_module(f"benchmarks.adapters.{name}")

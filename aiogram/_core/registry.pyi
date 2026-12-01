# Hand-written stub of the native submodule `aiogram._core.registry`
# (crates/aiogram-core/src/views/registry.rs), checked against the built module by
# `make stubtest` (PD-36): the registered subclasses of the B spike (B-08; not wired into
# `aiogram.types`, PD-03).
from typing import TypeVar

from .views import TelegramObject

__all__ = ["register"]

_T = TypeVar("_T", bound=TelegramObject)

def register(base: type[_T], sub: type[_T]) -> None:
    """Make the decoder create ``sub`` wherever it creates ``base`` (children, union members,
    the ``aiogram._core.decode`` entry points); ``register(base, base)`` restores the default.

    ``base`` is a concrete type class, ``sub`` a non-abstract subclass of it (``TypeError``
    otherwise); its ``__new__`` / ``__init__`` never run for decoded objects. Replacing one
    registered subclass with another warns (``RuntimeWarning``).

    Type checkers solve ``_T`` to the common base of both arguments, so a ``sub`` of an unrelated
    type passes them and fails here at runtime."""

"""AttrsAdapter: see :mod:`aiogram.fsm.data.adapters`."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, TypeVar, cast

from aiogram._core import conv
from aiogram.fsm.data import _ConverterAdapter
from aiogram.fsm.data.adapters import _missing
from aiogram.utils._converters import _Compiler
from aiogram.utils.converters import MISSING

try:
    # typed as Any: the library's own annotations differ across its supported versions
    attrs: Any = importlib.import_module("attrs")
except ImportError as error:
    raise _missing("attrs", "AttrsAdapter") from error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from aiogram._core.conv import JsonSchema

__all__ = ["AttrsAdapter"]

_T = TypeVar("_T")


class AttrsAdapter(_ConverterAdapter):
    """attrs classes (``attrs.has(tp)``), through the converter core: field annotations are
    converted as in :class:`~aiogram.fsm.data.FSMData` (nested attrs classes and dataclasses
    included), then the class is called, so attrs converters and validators run.

    Not supported (``TypeError``): a field whose ``__init__`` argument differs from its name
    (a private ``_x`` field, ``alias=``), ``Factory(takes_self=True)``, and
    ``update_data(obj)`` (attrs does not record the fields set explicitly).
    """

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and bool(attrs.has(tp))

    def schema(self, tp: type[_T]) -> JsonSchema[_T]:
        schema = vars(tp).get("__aiogram_attrs_json__")
        if schema is None:
            schema = conv.JsonSchema(_AttrsCompiler(tp, {}).foreign(tp))
            # stored on the class like json_schema(); not under its name, so json_schema()
            # keeps rejecting attrs classes
            setattr(tp, "__aiogram_attrs_json__", schema)  # noqa: B010
        return cast("JsonSchema[_T]", schema)


class _AttrsCompiler(_Compiler):
    """The converter-core compiler, with attrs classes compiled as foreign classes."""

    def class_kind(self, tp: type) -> conv.Kind:
        if attrs.has(tp) and getattr(tp, "__aiogram_converter__", None) is None:
            return conv.Kind.model(self.foreign(tp))
        return super().class_kind(tp)

    def foreign_items(
        self, tp: type, hints: Mapping[str, tuple[Any, type]]
    ) -> list[tuple[str, Any, Any]]:
        if not attrs.has(tp):
            return super().foreign_items(tp, hints)
        items = []
        for spec in attrs.fields(tp):
            if not spec.init:
                continue
            if spec.alias != spec.name:
                msg = (
                    f"{tp.__qualname__}.{spec.name}: the __init__ argument {spec.alias!r} "
                    f"differs from the field name, which is not supported"
                )
                raise TypeError(msg)
            default, factory = spec.default, MISSING
            if default is attrs.NOTHING:
                default = MISSING
            elif isinstance(default, attrs.Factory):
                if default.takes_self:
                    msg = (
                        f"{tp.__qualname__}.{spec.name}: Factory(takes_self=True) is not supported"
                    )
                    raise TypeError(msg)
                default, factory = MISSING, default.factory
            items.append((spec.name, default, factory))
        return items

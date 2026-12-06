"""MsgspecAdapter: see :mod:`aiogram.fsm.data.adapters`."""

from __future__ import annotations

import importlib
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, TypeVar, cast
from uuid import UUID

from aiogram.fsm.data.adapters import _missing, _unknown
from aiogram.utils.converters import ConversionError, ErrorDetail

try:
    # typed as Any: the library's own annotations differ across its supported versions
    msgspec: Any = importlib.import_module("msgspec")
except ImportError as error:
    raise _missing("msgspec", "MsgspecAdapter") from error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from aiogram.fsm.data import DataMode

__all__ = ["MsgspecAdapter"]

_T = TypeVar("_T")
# python mode (MemoryStorage) keeps these values as objects
_OBJECTS = (datetime, date, time, timedelta, Decimal, UUID, bytes, bytearray)


class MsgspecAdapter:
    """``msgspec.Struct`` subclasses (not ``array_like``): ``msgspec.convert`` /
    ``msgspec.to_builtins``. Stored keys are the encoded names (``rename=``)."""

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and issubclass(tp, msgspec.Struct)

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        config = cast(Any, tp).__struct_config__
        if config.forbid_unknown_fields:  # the protocol ignores keys the type does not declare
            declared = {spec.encode_name for spec in msgspec.structs.fields(tp)}
            declared.add(config.tag_field)
            data = {key: value for key, value in data.items() if key in declared}
        # convert reads the JSON forms (strings for datetime, Decimal, ...) and the objects
        # alike; str_keys: JSON turned the keys of a dict[int, ...] into strings
        try:
            return cast(_T, msgspec.convert(dict(data), tp, str_keys=mode == "json"))
        except msgspec.ValidationError as error:  # not a ValueError before msgspec 0.21
            raise ConversionError(
                f"loading {tp.__qualname__}", [ErrorDetail((), str(error))]
            ) from None

    def dump(
        self, obj: Any, *, exclude_unset: bool = False, mode: DataMode = "json"
    ) -> dict[str, Any]:
        if exclude_unset:
            # every field that is not UNSET, whatever omit_defaults says (see the module doc)
            return {
                spec.encode_name: self._to_builtins(value, mode)
                for spec in msgspec.structs.fields(obj)
                if (value := getattr(obj, spec.name)) is not msgspec.UNSET
            }
        dumped = self._to_builtins(obj, mode)
        if not isinstance(dumped, dict):
            msg = f"{type(obj).__qualname__} is an array_like Struct, which is not supported"
            raise TypeError(msg)
        return dumped

    def dump_fields(
        self, tp: type, values: Mapping[str, Any], *, mode: DataMode = "json"
    ) -> dict[str, Any]:
        fields = {spec.name: spec for spec in msgspec.structs.fields(tp)}
        dumped: dict[str, Any] = {}
        errors: list[ErrorDetail] = []
        for name, value in values.items():
            spec = fields.get(name)
            if spec is None:
                raise _unknown(tp, name)
            try:
                checked = msgspec.convert(value, spec.type)
            except msgspec.ValidationError as error:
                errors.append(ErrorDetail((spec.encode_name,), str(error), value))
                continue
            dumped[spec.encode_name] = self._to_builtins(checked, mode)
        if errors:
            raise ConversionError(f"dumping {tp.__qualname__}", errors)
        return dumped

    def _to_builtins(self, value: Any, mode: DataMode) -> Any:
        if mode == "json":  # str_keys: JSON (and BSON) objects have string keys only
            return msgspec.to_builtins(value, str_keys=True)
        return msgspec.to_builtins(value, builtin_types=_OBJECTS)

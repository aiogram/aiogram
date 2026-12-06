"""
Optional typed-FSM-data adapters for third-party model libraries (D30): pydantic, attrs and
msgspec. Register one on the dispatcher, then use its models as FSM data::

    dp = Dispatcher(fsm_data_adapters=[PydanticAdapter()])
    form = await state.get_data(OrderForm)

aiogram does not depend on these libraries (D14): importing this module imports none of them,
and an adapter imports its library when it is constructed (``ImportError`` with an install hint
when it is missing).

What a typed patch writes (``update_data(form)``, D115) differs per library, because each one
records "explicitly set" differently:

- pydantic: the fields in ``model_fields_set`` (constructor arguments, keys present on load);
- attrs: not recorded, so ``update_data(form)`` raises ``TypeError`` (as for dataclasses); use
  ``update_data(Form, **patch)`` or ``set_data(form)``;
- msgspec: every field whose value is not ``msgspec.UNSET``. A field with any other default is
  always written: declare patch fields as ``T | msgspec.UnsetType = msgspec.UNSET``.

``update_data(Form, field=value)`` checks each value against the field's type and constraints
in all three. Model-level hooks that need the whole object (pydantic field and model validators,
serializers) run on the load that ``update_data`` returns.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Mapping
from copy import copy
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, TypeVar, cast
from uuid import UUID

from aiogram._core import conv
from aiogram.fsm.data import DataMode, _ConverterAdapter
from aiogram.utils._converters import _Compiler
from aiogram.utils.converters import MISSING, ConversionError, ErrorDetail

if TYPE_CHECKING:
    from types import ModuleType

    from aiogram._core.conv import JsonSchema

__all__ = ["AttrsAdapter", "MsgspecAdapter", "PydanticAdapter"]

_T = TypeVar("_T")


def _require(module: str, adapter: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except ImportError as error:
        msg = f"{adapter} needs {module}: pip install {module}"
        raise ImportError(msg, name=module) from error


def _unknown(tp: type, name: str) -> TypeError:
    return TypeError(f"{tp.__qualname__} has no field {name!r}")


# ---------------------------------------------------------------------------------------------
# pydantic
# ---------------------------------------------------------------------------------------------


class PydanticAdapter:
    """``pydantic.BaseModel`` subclasses.

    Stored keys are the serialization aliases (``model_dump(by_alias=True)``); a field loaded
    from another key (a different ``validation_alias``, an ``AliasPath``) is a ``TypeError``,
    because its value would not come back. JSON-mode loads go through ``model_validate_json``,
    so strict models accept the JSON forms they wrote. ``extra="forbid"`` models ignore the
    other keys stored with them.
    """

    def __init__(self) -> None:
        self._pydantic = _require("pydantic", type(self).__name__)

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and issubclass(tp, self._pydantic.BaseModel)

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        model = cast(Any, tp)
        info = self._info(tp)
        if info.forbid:
            data = {key: value for key, value in data.items() if key in info.readable}
        try:
            if mode == "json":
                return cast(_T, model.model_validate_json(json.dumps(data)))
            return cast(_T, model.model_validate(data))
        except self._pydantic.ValidationError as error:
            raise _pydantic_error(f"loading {tp.__qualname__}", error) from None

    def dump(
        self, obj: Any, *, exclude_unset: bool = False, mode: DataMode = "json"
    ) -> dict[str, Any]:
        self._info(type(obj))
        include = obj.model_fields_set if exclude_unset else None
        dumped: dict[str, Any] = obj.model_dump(mode=mode, by_alias=True, include=include)
        return dumped

    def dump_fields(
        self, tp: type, values: Mapping[str, Any], *, mode: DataMode = "json"
    ) -> dict[str, Any]:
        info = self._info(tp)
        dumped: dict[str, Any] = {}
        errors: list[ErrorDetail] = []
        for name, value in values.items():
            if name not in info.keys:
                raise _unknown(tp, name)
            patch = info.patch(tp, name)
            try:
                checked = patch.__pydantic_validator__.validate_assignment(
                    patch.model_construct(), name, value
                )
            except self._pydantic.ValidationError as error:
                errors.extend(
                    detail._replace(loc=(info.keys[name], *detail.loc[1:]))
                    for detail in _pydantic_error("", error).errors
                )
                continue
            # the model's dump of this one field: its alias, its exclude=
            dumped.update(checked.model_dump(mode=mode, by_alias=True, include={name}))
        if errors:
            raise ConversionError(f"dumping {tp.__qualname__}", errors)
        return dumped

    def _info(self, tp: type) -> _PydanticInfo:
        info = vars(tp).get("__aiogram_pydantic__")
        if info is None:
            info = _PydanticInfo(self._pydantic, tp)
            setattr(tp, "__aiogram_pydantic__", info)  # noqa: B010
        return cast(_PydanticInfo, info)


class _PydanticInfo:
    """What the adapter needs of one model class, stored on the class: stored keys, the keys a
    load reads (for ``extra="forbid"``) and the typed-patch models."""

    def __init__(self, pydantic: Any, tp: Any) -> None:
        self.pydantic = pydantic
        config = tp.model_config
        by_name = bool(config.get("populate_by_name") or config.get("validate_by_name"))
        self.keys: dict[str, str] = {}
        readable: set[str] = set()  # every key a load reads, for the extra="forbid" filter
        for name, field in tp.model_fields.items():
            key = field.serialization_alias or name
            read = field.validation_alias or field.alias or name
            accepted = read.choices if isinstance(read, pydantic.AliasChoices) else [read]
            if key not in accepted and not (by_name and key == name):
                msg = (
                    f"{tp.__qualname__}.{name}: stored under {key!r} (its serialization alias) "
                    f"but loaded from {read!r}, which is not supported"
                )
                raise TypeError(msg)
            self.keys[name] = key
            readable.update(  # an AliasPath reads its first key
                choice.path[0] if isinstance(choice, pydantic.AliasPath) else choice
                for choice in accepted
            )
            if by_name:
                readable.add(name)
        self.readable = frozenset(readable)
        self.forbid = config.get("extra") == "forbid"
        self.patches: dict[str, Any] = {}

    def patch(self, tp: Any, name: str) -> Any:
        """A one-field model with the field's type, constraints, alias and the model config:
        ``validate_assignment`` checks a value without the other fields. Not frozen, and
        required, so ``model_construct()`` runs no default factory."""
        model = self.patches.get(name)
        if model is None:
            field = copy(tp.model_fields[name])
            field.default = importlib.import_module("pydantic_core").PydanticUndefined
            field.default_factory = None
            field.frozen = None
            model = self.pydantic.create_model(
                f"{tp.__qualname__}.{name}",
                __config__=tp.model_config,
                **{name: (field.annotation, field)},
            )
            self.patches[name] = model
        return model


def _pydantic_error(title: str, error: Any) -> ConversionError:
    return ConversionError(
        title,
        [ErrorDetail(tuple(item["loc"]), item["msg"], item["input"]) for item in error.errors()],
    )


# ---------------------------------------------------------------------------------------------
# attrs
# ---------------------------------------------------------------------------------------------


class AttrsAdapter(_ConverterAdapter):
    """attrs classes (``attrs.has(tp)``), through the converter core: field annotations are
    converted as in :class:`~aiogram.fsm.data.FSMData` (nested attrs classes and dataclasses
    included), then the class is called, so attrs converters and validators run.

    Not supported (``TypeError``): a field whose ``__init__`` argument differs from its name
    (a private ``_x`` field, ``alias=``), ``Factory(takes_self=True)``, and
    ``update_data(obj)`` (attrs does not record the fields set explicitly).
    """

    def __init__(self) -> None:
        self._attrs = _require("attrs", type(self).__name__)

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and bool(self._attrs.has(tp))

    def schema(self, tp: type[_T]) -> JsonSchema[_T]:
        schema = vars(tp).get("__aiogram_attrs_json__")
        if schema is None:
            schema = conv.JsonSchema(_AttrsCompiler(tp, {}, attrs=self._attrs).foreign(tp))
            # stored on the class like json_schema(); not under its name, so json_schema()
            # keeps rejecting attrs classes
            setattr(tp, "__aiogram_attrs_json__", schema)  # noqa: B010
        return cast("JsonSchema[_T]", schema)


class _AttrsCompiler(_Compiler):
    """The converter-core compiler, with attrs classes compiled as foreign classes."""

    def __init__(self, owner: Any, converters: Mapping[type, Any], *, attrs: Any) -> None:
        super().__init__(owner, converters)
        self.attrs = attrs

    def class_kind(self, tp: type) -> conv.Kind:
        if self.attrs.has(tp) and getattr(tp, "__aiogram_converter__", None) is None:
            return conv.Kind.model(self.foreign(tp))
        return super().class_kind(tp)

    def foreign_items(
        self, tp: type, hints: Mapping[str, tuple[Any, type]]
    ) -> list[tuple[str, Any, Any]]:
        if not self.attrs.has(tp):
            return super().foreign_items(tp, hints)
        items = []
        for spec in self.attrs.fields(tp):
            if not spec.init:
                continue
            if spec.alias != spec.name:
                msg = (
                    f"{tp.__qualname__}.{spec.name}: the __init__ argument {spec.alias!r} "
                    f"differs from the field name, which is not supported"
                )
                raise TypeError(msg)
            default, factory = spec.default, MISSING
            if default is self.attrs.NOTHING:
                default = MISSING
            elif isinstance(default, self.attrs.Factory):
                if default.takes_self:
                    msg = (
                        f"{tp.__qualname__}.{spec.name}: Factory(takes_self=True) is not supported"
                    )
                    raise TypeError(msg)
                default, factory = MISSING, default.factory
            items.append((spec.name, default, factory))
        return items


# ---------------------------------------------------------------------------------------------
# msgspec
# ---------------------------------------------------------------------------------------------


class MsgspecAdapter:
    """``msgspec.Struct`` subclasses (not ``array_like``): ``msgspec.convert`` /
    ``msgspec.to_builtins``. Stored keys are the encoded names (``rename=``)."""

    def __init__(self) -> None:
        self._msgspec = _require("msgspec", type(self).__name__)
        # python mode (MemoryStorage) keeps these values as objects
        self._objects = (datetime, date, time, timedelta, Decimal, UUID, bytes, bytearray)

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and issubclass(tp, self._msgspec.Struct)

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        config = cast(Any, tp).__struct_config__
        if config.forbid_unknown_fields:  # the protocol ignores keys the type does not declare
            declared = {spec.encode_name for spec in self._msgspec.structs.fields(tp)}
            declared.add(config.tag_field)
            data = {key: value for key, value in data.items() if key in declared}
        # convert reads the JSON forms (strings for datetime, Decimal, ...) and the objects
        # alike; str_keys: JSON turned the keys of a dict[int, ...] into strings
        try:
            return cast(_T, self._msgspec.convert(dict(data), tp, str_keys=mode == "json"))
        except self._msgspec.ValidationError as error:  # not a ValueError before msgspec 0.21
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
                for spec in self._msgspec.structs.fields(obj)
                if (value := getattr(obj, spec.name)) is not self._msgspec.UNSET
            }
        dumped = self._to_builtins(obj, mode)
        if not isinstance(dumped, dict):
            msg = f"{type(obj).__qualname__} is an array_like Struct, which is not supported"
            raise TypeError(msg)
        return dumped

    def dump_fields(
        self, tp: type, values: Mapping[str, Any], *, mode: DataMode = "json"
    ) -> dict[str, Any]:
        fields = {spec.name: spec for spec in self._msgspec.structs.fields(tp)}
        dumped: dict[str, Any] = {}
        errors: list[ErrorDetail] = []
        for name, value in values.items():
            spec = fields.get(name)
            if spec is None:
                raise _unknown(tp, name)
            try:
                checked = self._msgspec.convert(value, spec.type)
            except self._msgspec.ValidationError as error:
                errors.append(ErrorDetail((spec.encode_name,), str(error), value))
                continue
            dumped[spec.encode_name] = self._to_builtins(checked, mode)
        if errors:
            raise ConversionError(f"dumping {tp.__qualname__}", errors)
        return dumped

    def _to_builtins(self, value: Any, mode: DataMode) -> Any:
        if mode == "json":  # str_keys: JSON (and BSON) objects have string keys only
            return self._msgspec.to_builtins(value, str_keys=True)
        return self._msgspec.to_builtins(value, builtin_types=self._objects)

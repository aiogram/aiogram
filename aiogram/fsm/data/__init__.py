"""
Typed FSM data (D30, D115, F-09): :class:`FSMData`, the :class:`DataAdapter` protocol and
:class:`FSMDataError`.

Storage stays dict-based: :class:`~aiogram.fsm.context.FSMContext` converts at its boundary
(``get_data(OrderForm)``, ``update_data(OrderForm, qty=2)``, ``set_data(form)``). Importing this
module loads the converter core (``aiogram._core``), so ``import aiogram`` does not import it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Literal, Protocol, Self, TypeVar, dataclass_transform

from aiogram._core.conv import JsonSchema
from aiogram.utils._converters import ModelBase, _all_declarations, fields_set, json_schema
from aiogram.utils.converters import MISSING, ConversionError, ErrorDetail, field

__all__ = ["DataAdapter", "DataMode", "FSMData", "FSMDataError"]

_T = TypeVar("_T")

DataMode = Literal["json", "python"]
"""``"json"``: JSON-shaped values (every storage but MemoryStorage); ``"python"``: field values
as they are (``datetime``, ``Decimal``, nested models), for storages with
:attr:`~aiogram.fsm.storage.base.BaseStorage.stores_objects`."""


@dataclass_transform(
    kw_only_default=True,
    frozen_default=True,
    field_specifiers=(field, dataclasses.field),
)
class FSMData(ModelBase, frozen=True):
    """Typed FSM data: a frozen model with a keyword-only, validating constructor.

    Fields are annotated class attributes, as in a dataclass; defaults, ``field(...)``, ``Key``
    and converters come from :mod:`aiogram.utils.converters`. Mutable defaults are copied per
    instance. Class keywords: ``rename=``, ``converters=``, ``slots=True``.
    """

    __slots__ = ()

    def replace(self, **changes: Any) -> Self:
        """A copy with ``changes`` applied, checked by the constructor (``copy.replace`` on
        Python 3.13+)."""
        return self.__replace__(**changes)


class FSMDataError(Exception):
    """Stored FSM data that does not load into the requested type.

    :attr:`raw` is the stored dict, so a handler can inspect it or reset the state
    (``await state.clear()``); :attr:`errors` lists the failing fields (``ErrorDetail.loc`` is
    the path of stored keys), empty when the adapter gave no field paths.
    """

    def __init__(self, tp: type, raw: Mapping[str, Any], errors: list[ErrorDetail]) -> None:
        self.tp = tp
        self.raw = raw
        self.errors = errors
        super().__init__(tp, raw, errors)

    def __str__(self) -> str:
        text = f"stored FSM data does not load into {self.tp.__qualname__}"
        if self.__cause__ is not None:
            text += f": {self.__cause__}"
        return text


class DataAdapter(Protocol):
    """Converts one family of types (``supports``) to and from stored FSM data.

    ``load`` raises ``ValueError`` (or a subclass, such as ``ConversionError``) for data that
    does not load: :class:`~aiogram.fsm.context.FSMContext` turns it into :class:`FSMDataError`.
    ``mode`` is ``"json"`` (JSON-shaped values) or ``"python"`` (values as they are, for
    MemoryStorage).
    """

    def supports(self, tp: type) -> bool:
        """Whether this adapter handles ``tp`` (and its instances)."""

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        """Build ``tp`` from stored data; undeclared keys are ignored."""

    def dump(
        self, obj: Any, *, exclude_unset: bool = False, mode: DataMode = "json"
    ) -> dict[str, Any]:
        """Stored data of ``obj``; ``exclude_unset``: only fields given explicitly (D115)."""

    def dump_fields(
        self, tp: type, values: Mapping[str, Any], *, mode: DataMode = "json"
    ) -> dict[str, Any]:
        """Check and dump some fields of ``tp`` (a typed patch): attribute names in, stored keys
        out. An unknown name is a ``TypeError``."""


def _init_fields(tp: type) -> dict[str, bool]:
    """Constructor fields of ``tp``: name -> required."""
    if issubclass(tp, ModelBase):
        return {
            decl.name: decl.default is MISSING and decl.factory is MISSING
            for decl in _all_declarations(tp)
            if decl.init
        }
    return {
        f.name: f.default is MISSING and f.default_factory is MISSING
        for f in dataclasses.fields(tp)  # type: ignore[arg-type]  # a dataclass here
        if f.init
    }


class _ConverterAdapter:
    """The built-in adapter: :class:`FSMData` subclasses and stdlib dataclasses, through the
    F-08 JSON schema."""

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and (issubclass(tp, FSMData) or dataclasses.is_dataclass(tp))

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        schema = json_schema(tp)
        if mode == "json":
            return schema.load(data)
        # python mode: the stored values are objects, which the JSON load rejects; the strict
        # constructor checks them instead
        keys = schema.keys
        kwargs: dict[str, Any] = {}
        errors: list[ErrorDetail] = []
        for name, required in _init_fields(tp).items():
            key, fallbacks = keys[name]
            for stored in (key, *fallbacks):
                if stored in data:
                    kwargs[name] = data[stored]
                    break
            else:
                if required:
                    errors.append(ErrorDetail((key,), "field required"))
        if errors:
            raise ConversionError(f"loading {tp.__qualname__}", errors)
        # deep copies: a frozen model must not share a list with the stored data
        obj = tp(**deepcopy(kwargs))
        if not issubclass(tp, ModelBase):  # a dataclass constructor checks nothing
            try:
                schema.dump(obj)
            except ConversionError as error:
                raise ConversionError(f"loading {tp.__qualname__}", error.errors) from None
        return obj

    def dump(
        self, obj: Any, *, exclude_unset: bool = False, mode: DataMode = "json"
    ) -> dict[str, Any]:
        tp = type(obj)
        if exclude_unset and not isinstance(obj, ModelBase):
            msg = (
                f"{tp.__qualname__} is a dataclass, which does not record the fields set "
                f"explicitly: use update_data({tp.__qualname__}, **patch) or set_data(obj)"
            )
            raise TypeError(msg)
        schema = json_schema(tp)
        if mode == "json":
            return schema.dump(obj, exclude_unset=exclude_unset)
        names = fields_set(obj) if exclude_unset else schema.keys.keys()
        schema.dump(obj)  # the same checks as the JSON dump
        return deepcopy({schema.keys[name][0]: getattr(obj, name) for name in names})

    def dump_fields(
        self, tp: type, values: Mapping[str, Any], *, mode: DataMode = "json"
    ) -> dict[str, Any]:
        schema: JsonSchema[Any] = json_schema(tp)
        dumped = schema.dump_fields(values)  # checks the values in both modes
        if mode == "json":
            return dumped
        keys = schema.keys
        return deepcopy({keys[name][0]: value for name, value in values.items()})


_BUILTIN_ADAPTERS: tuple[DataAdapter, ...] = (_ConverterAdapter(),)

"""PydanticAdapter: see :mod:`aiogram.fsm.data.adapters`."""

from __future__ import annotations

import importlib
import json
from copy import copy
from typing import TYPE_CHECKING, Any, TypeVar, cast

from aiogram.fsm.data.adapters import _missing, _unknown
from aiogram.utils.converters import ConversionError, ErrorDetail

try:
    # typed as Any: the library's own annotations differ across its supported versions
    pydantic: Any = importlib.import_module("pydantic")
    from pydantic_core import PydanticUndefined
except ImportError as error:
    raise _missing("pydantic", "PydanticAdapter") from error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from aiogram.fsm.data import DataMode

__all__ = ["PydanticAdapter"]

_T = TypeVar("_T")


class PydanticAdapter:
    """``pydantic.BaseModel`` subclasses.

    Stored keys are the serialization aliases (``model_dump(by_alias=True)``); a field loaded
    from another key (a different ``validation_alias``, an ``AliasPath``) is a ``TypeError``,
    because its value would not come back. JSON-mode loads go through ``model_validate_json``,
    so strict models accept the JSON forms they wrote. Dumps use ``round_trip=True``: a
    ``Json[T]`` field is stored as the JSON string it loads from, and computed fields are not
    stored. ``extra="forbid"`` and ``extra="allow"`` models ignore the other keys stored with
    them: an ``allow`` model's extras are written, but not read back.
    """

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and issubclass(tp, pydantic.BaseModel)

    def load(self, tp: type[_T], data: Mapping[str, Any], *, mode: DataMode = "json") -> _T:
        model = cast(Any, tp)
        info = self._info(tp)
        if info.filtered:
            data = {key: value for key, value in data.items() if key in info.readable}
        try:
            if mode == "json":
                return cast(_T, model.model_validate_json(json.dumps(data)))
            return cast(_T, model.model_validate(data))
        except pydantic.ValidationError as error:
            raise _pydantic_error(f"loading {tp.__qualname__}", error) from None

    def dump(
        self, obj: Any, *, exclude_unset: bool = False, mode: DataMode = "json"
    ) -> dict[str, Any]:
        self._info(type(obj))
        include = obj.model_fields_set if exclude_unset else None
        dumped: dict[str, Any] = obj.model_dump(
            mode=mode, by_alias=True, round_trip=True, include=include
        )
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
            except pydantic.ValidationError as error:
                errors.extend(
                    detail._replace(loc=(info.keys[name], *detail.loc[1:]))
                    for detail in _pydantic_error("", error).errors
                )
                continue
            # the model's dump of this one field: its alias, its exclude=
            dumped.update(
                checked.model_dump(mode=mode, by_alias=True, round_trip=True, include={name})
            )
        if errors:
            raise ConversionError(f"dumping {tp.__qualname__}", errors)
        return dumped

    def _info(self, tp: type) -> _PydanticInfo:
        info = vars(tp).get("__aiogram_pydantic__")
        if info is None:
            info = _PydanticInfo(tp)
            setattr(tp, "__aiogram_pydantic__", info)  # noqa: B010
        return cast(_PydanticInfo, info)


class _PydanticInfo:
    """What the adapter needs of one model class, stored on the class: stored keys, the keys a
    load reads (for ``extra="forbid"`` / ``"allow"``) and the typed-patch models."""

    def __init__(self, tp: Any) -> None:
        config = tp.model_config
        by_name = bool(config.get("populate_by_name") or config.get("validate_by_name"))
        self.keys: dict[str, str] = {}
        readable: set[str] = (
            set()
        )  # every key a load reads, for the extra="forbid" / "allow" filter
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
        # forbid would reject the other keys, allow would take them as extras
        self.filtered = config.get("extra") in {"forbid", "allow"}
        self.patches: dict[str, Any] = {}

    def patch(self, tp: Any, name: str) -> Any:
        """A one-field model with the field's type, constraints, alias and the model config:
        ``validate_assignment`` checks a value without the other fields. Not frozen, and
        required, so ``model_construct()`` runs no default factory."""
        model = self.patches.get(name)
        if model is None:
            field = copy(tp.model_fields[name])
            field.default = PydanticUndefined
            field.default_factory = None
            field.frozen = None
            model = pydantic.create_model(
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

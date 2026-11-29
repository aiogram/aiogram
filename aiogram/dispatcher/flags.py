from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast, dataclass_transform, overload

from magic_filter import AttrDict, MagicFilter

if TYPE_CHECKING:
    from aiogram.dispatcher.event.handler import HandlerObject


_T = TypeVar("_T")
_F = TypeVar("_F", bound=Callable[..., Any])

# Process-wide: flag name -> spec class (D58)
_SPECS: dict[str, type[Any]] = {}


class FlagSpec:
    """
    Optional base class of a :func:`flag_spec` class: it only tells type checkers that a spec
    instance is a handler decorator (:code:`@Throttle(rate=1)`).
    """

    __flag_name__: ClassVar[str]

    def __call__(self, handler: _F, /) -> _F:
        handler.aiogram_flag = {  # type: ignore[attr-defined]
            **extract_flags_from_object(handler),
            self.__flag_name__: self,
        }
        return handler


def _snake_case(name: str) -> str:
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()


@overload
@dataclass_transform(frozen_default=True)
def flag_spec(cls: type[_T], /) -> type[_T]: ...


@overload
@dataclass_transform(frozen_default=True)
def flag_spec(*, name: str | None = None) -> Callable[[type[_T]], type[_T]]: ...


def flag_spec(cls: type[Any] | None = None, /, *, name: str | None = None) -> Any:
    """
    Declare a typed flag: the class becomes a frozen dataclass registered under ``name`` (default:
    the snake-case class name, :code:`Throttle` -> :code:`throttle`).

    An instance is a handler decorator and a value for :code:`Router(flags=[...])`.
    ``flags.<name>(...)`` is validated against the class, :func:`get_flag` returns the instance.

    :raises ValueError: the name is already registered
    """

    def wrap(cls: type[Any]) -> type[Any]:
        flag_name = name or _snake_case(cls.__name__.lstrip("_"))
        if flag_name in _SPECS:
            msg = f"Flag spec {flag_name!r} is already registered by {_SPECS[flag_name]!r}"
            raise ValueError(msg)
        cls = dataclass(frozen=True)(cls)
        cls.__flag_name__ = flag_name
        if not any("__call__" in vars(k) for k in cls.__mro__):
            cls.__call__ = FlagSpec.__call__
        _SPECS[flag_name] = cls
        return cls

    return wrap if cls is None else wrap(cls)


def normalize_flags(flags: Mapping[str, Any] | Iterable[Any] | None) -> dict[str, Any]:
    """Flags of :code:`Router(flags=...)`: a mapping, or an iterable of spec instances"""
    if flags is None:
        return {}
    if isinstance(flags, Mapping):
        return dict(flags)
    result: dict[str, Any] = {}
    for spec in flags:
        flag_name = getattr(type(spec), "__flag_name__", None)
        if flag_name is None or _SPECS.get(flag_name) is not type(spec):
            msg = f"Expected a flag spec instance (see flag_spec), got {spec!r}"
            raise TypeError(msg)
        result[flag_name] = spec
    return result


@dataclass(frozen=True)
class Flag:
    name: str
    value: Any


@dataclass(frozen=True)
class FlagDecorator:
    flag: Flag

    @classmethod
    def _with_flag(cls, flag: Flag) -> FlagDecorator:
        return cls(flag)

    def _with_value(self, value: Any) -> FlagDecorator:
        new_flag = Flag(self.flag.name, value)
        return self._with_flag(new_flag)._validated()

    def _validated(self) -> FlagDecorator:
        """Check the value against the spec registered under the name (if any)"""
        spec = _SPECS.get(self.flag.name)
        value = self.flag.value
        if spec is None or isinstance(value, spec):
            return self
        if value is True:  # bare `@flags.name`
            return self._with_flag(Flag(self.flag.name, spec()))
        if isinstance(value, Mapping):
            return self._with_flag(Flag(self.flag.name, spec(**value)))
        msg = f"Flag {self.flag.name!r} expects {spec.__name__}, got {value!r}"
        raise TypeError(msg)

    @overload
    def __call__(self, value: Callable[..., Any], /) -> Callable[..., Any]:
        pass

    @overload
    def __call__(self, value: Any, /) -> FlagDecorator:
        pass

    @overload
    def __call__(self, **kwargs: Any) -> FlagDecorator:
        pass

    def __call__(
        self,
        value: Any | None = None,
        **kwargs: Any,
    ) -> Callable[..., Any] | FlagDecorator:
        if value and kwargs:
            msg = "The arguments `value` and **kwargs can not be used together"
            raise ValueError(msg)

        if value is not None and callable(value) and not _is_spec(value):
            value.aiogram_flag = {
                **extract_flags_from_object(value),
                self.flag.name: self._validated().flag.value,
            }
            return cast(Callable[..., Any], value)
        return self._with_value(AttrDict(kwargs) if value is None else value)


if TYPE_CHECKING:

    class _ChatActionFlagProtocol(FlagDecorator):
        def __call__(  # type: ignore[override]
            self,
            action: str = ...,
            interval: float = ...,
            initial_sleep: float = ...,
            **kwargs: Any,
        ) -> FlagDecorator:
            pass


class FlagGenerator:
    def __getattr__(self, name: str) -> FlagDecorator:
        if name[0] == "_":
            msg = "Flag name must NOT start with underscore"
            raise AttributeError(msg)
        return FlagDecorator(Flag(name, True))

    if TYPE_CHECKING:
        chat_action: _ChatActionFlagProtocol


def _is_spec(value: Any) -> bool:
    return _SPECS.get(getattr(type(value), "__flag_name__", None)) is type(value)  # type: ignore[arg-type]


def extract_flags_from_object(obj: Any) -> dict[str, Any]:
    if not hasattr(obj, "aiogram_flag"):
        return {}
    return cast(dict[str, Any], obj.aiogram_flag)


def extract_flags(handler: HandlerObject | dict[str, Any]) -> dict[str, Any]:
    """
    Extract flags from handler or middleware context data

    :param handler: handler object or data
    :return: dictionary with all handler flags
    """
    if isinstance(handler, dict) and "handler" in handler:
        handler = handler["handler"]
    if hasattr(handler, "flags"):
        return handler.flags
    return {}


@overload
def get_flag(
    handler: HandlerObject | dict[str, Any],
    name: type[_T],
    *,
    default: _T | None = None,
) -> _T | None: ...


@overload
def get_flag(
    handler: HandlerObject | dict[str, Any],
    name: str,
    *,
    default: Any | None = None,
) -> Any: ...


def get_flag(
    handler: HandlerObject | dict[str, Any],
    name: type[Any] | str,
    *,
    default: Any | None = None,
) -> Any:
    """
    Get flag by name or by its :func:`flag_spec` class

    :param handler: handler object or data
    :param name: name of the flag, or a spec class (the result is then an instance of it)
    :param default: default value (None)
    :return: value of the flag or default
    :raises TypeError: a spec class is asked, but the flag holds something else
    """
    flags = extract_flags(handler)
    if isinstance(name, str):
        return flags.get(name, default)
    flag_name = getattr(name, "__flag_name__", None)
    if flag_name is None:
        msg = f"{name!r} is not a flag spec (see flag_spec)"
        raise TypeError(msg)
    if flag_name not in flags:
        return default
    value = flags[flag_name]
    if not isinstance(value, name):
        msg = f"Flag {flag_name!r} holds {value!r}, not {name.__name__}"
        raise TypeError(msg)
    return value


def check_flags(handler: HandlerObject | dict[str, Any], magic: MagicFilter) -> Any:
    """
    Check flags via magic filter

    :param handler: handler object or data
    :param magic: instance of the magic
    :return: the result of magic filter check
    """
    flags = extract_flags(handler)
    return magic.resolve(AttrDict(flags))

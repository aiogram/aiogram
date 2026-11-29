# Typed flag specs (D58, E-10): what mypy sees through `flag_spec` and `get_flag`.
from collections.abc import Callable, Coroutine
from typing import Any, assert_type

from aiogram import FlagSpec, flag_spec
from aiogram.dispatcher.flags import get_flag


@flag_spec
class Throttle(FlagSpec):
    rate: float
    key: str = "user"


@Throttle(rate=1)
async def handler() -> None: ...


assert_type(handler, Callable[[], Coroutine[Any, Any, None]])
data: dict[str, Any] = {}
assert_type(get_flag(data, Throttle), Throttle | None)
assert_type(get_flag(data, "throttle"), Any)

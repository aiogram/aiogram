"""Callables with stringized annotations for ``test_di.py`` (not collected: no ``test_`` prefix)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

if TYPE_CHECKING:
    import decimal
    from decimal import Decimal


class Answer:
    pass


AnswerInt = Annotated[int, Answer()]


async def handler(
    event: Any,
    direct: Annotated[int, Answer()],
    alias: AnswerInt,
    hidden: Annotated[Decimal, Answer()],
    plain: Decimal,
    broken: Annotated[int, NotDefined()],  # noqa: F821 - an unresolvable marker
    qualified: Annotated[decimal.Decimal | None, Answer()],
    quoted: "Annotated[int, Answer()]",  # noqa: UP037 - a string in a string
    optional: Annotated[int, Answer()] | None = None,
) -> dict[str, Any]:
    return {
        "direct": direct,
        "alias": alias,
        "hidden": hidden,
        "plain": plain,
        "broken": broken,
        "qualified": qualified,
        "quoted": quoted,
        "optional": optional,
    }


def factory() -> Any:
    local = Answer()

    async def closure(event: Any, value: Annotated[int, local]) -> Any:
        return value

    return closure


class BaseFilter:
    """Its ``__call__`` / ``__init__`` annotations name this module's ``Answer``."""

    def __init__(self, event: Any, value: Annotated[int, Answer()]) -> None: ...

    async def __call__(self, event: Any, value: Annotated[int, Answer()]) -> None: ...

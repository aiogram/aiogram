"""Callables with stringized annotations for ``test_di.py`` (not collected: no ``test_`` prefix)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

if TYPE_CHECKING:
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
    optional: Annotated[int, Answer()] | None = None,
) -> dict[str, Any]:
    return {
        "direct": direct,
        "alias": alias,
        "hidden": hidden,
        "plain": plain,
        "broken": broken,
        "optional": optional,
    }

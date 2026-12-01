# Typed FSM data (D30, D115, F-09): what mypy infers through the FSMContext overloads.
import dataclasses
from typing import Any, assert_type

from aiogram.fsm.context import FSMContext
from aiogram.fsm.data import FSMData


class OrderForm(FSMData):
    item_id: int
    qty: int = 1
    tags: list[str] = []


@dataclasses.dataclass
class Point:
    x: int


async def check(state: FSMContext) -> None:
    assert_type(await state.get_data(), dict[str, Any])
    assert_type(await state.get_data(OrderForm), OrderForm)
    assert_type(await state.get_data(Point), Point)

    assert_type(await state.update_data({"a": 1}), dict[str, Any])
    assert_type(await state.update_data(data={"a": 1}), dict[str, Any])
    assert_type(await state.update_data(a=1), dict[str, Any])
    assert_type(await state.update_data(), dict[str, Any])
    # patch names are checked at runtime only
    assert_type(await state.update_data(OrderForm, qty=2), OrderForm)
    assert_type(await state.update_data(OrderForm(item_id=5)), OrderForm)

    await state.set_data({"a": 1})
    form = OrderForm(item_id=1)
    await state.set_data(form.replace(qty=2))
    assert_type(form.replace(qty=2), OrderForm)

    form.qty = 3  # type: ignore[misc]  # frozen
    OrderForm(1)  # type: ignore[call-arg]  # keyword-only

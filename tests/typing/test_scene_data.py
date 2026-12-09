# Typed scene data (F-14, R16): what mypy infers through Scene[...] and SceneWizard[...].
from typing import Any, assert_type

from aiogram.fsm.data import FSMData
from aiogram.fsm.scene import Scene, SceneWizard
from aiogram.types import Message


class OrderForm(FSMData):
    item_id: int
    qty: int = 1


class Order(Scene[OrderForm], state="order"):
    async def handler(self, message: Message) -> None:
        assert_type(self.wizard, SceneWizard[OrderForm])
        assert_type(await self.wizard.get_data(), OrderForm)
        assert_type(await self.wizard.update_data(qty=2), OrderForm)
        assert_type(await self.wizard.update_data({"qty": 2}), OrderForm)
        assert_type(await self.wizard.update_data(OrderForm(item_id=1)), OrderForm)
        await self.wizard.set_data(OrderForm(item_id=1))
        await self.wizard.set_data({"item_id": 1})


class Plain(Scene, state="plain"):
    async def handler(self, message: Message) -> None:
        assert_type(self.wizard, SceneWizard[dict[str, Any]])
        assert_type(await self.wizard.get_data(), dict[str, Any])
        assert_type(await self.wizard.update_data(a=1), dict[str, Any])


class Explicit(Scene[dict[str, Any]], state="explicit"):
    async def handler(self, message: Message) -> None:
        assert_type(await self.wizard.get_data(), dict[str, Any])


async def goto_typed(wizard: SceneWizard[Any]) -> None:
    await wizard.goto(Order)  # a typed scene is accepted wherever a scene type is
    await wizard.goto(Plain)

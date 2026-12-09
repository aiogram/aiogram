import dataclasses
from typing import Any, Generic, TypeVar
from unittest.mock import AsyncMock

import pytest

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.data import FSMData, FSMDataError
from aiogram.fsm.scene import Scene, SceneRegistry, ScenesManager, SceneWizard
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

KEY = StorageKey(bot_id=42, chat_id=-42, user_id=42)


class OrderForm(FSMData):
    item_id: int
    qty: int = 1


@dataclasses.dataclass
class Point:
    x: int


class Order(Scene[OrderForm], state="order"):
    pass


class Plain(Scene, state="plain"):
    pass


class Explicit(Scene, state="explicit"):
    data = Point


class Both(Scene[OrderForm], state="both"):
    data = Point  # an explicit attribute wins over the generic argument


class Child(Order, state="child"):
    pass


class AnyScene(Scene[Any], state="any"):
    pass


class DictScene(Scene[dict], state="dict"):  # type: ignore[type-arg]
    pass


class Stringly(Scene[dict[str, Any]], state="stringly"):
    pass


_T = TypeVar("_T")


class Open(Scene[_T], Generic[_T], state="open"):  # type: ignore[misc]
    pass


class NotAType(Scene, state="not_a_type"):
    data = {"a": 1}


class Unrelated(Generic[_T]):
    pass


class GenericBase(Scene[OrderForm], Generic[_T], state="generic_base"):  # type: ignore[misc]
    pass


class Specialised(GenericBase[int], state="specialised"):  # the int is not the data type
    pass


class Mixed(Unrelated[int], Scene[OrderForm], state="mixed"):
    pass


SCENES = (
    GenericBase,
    Specialised,
    AnyScene,
    DictScene,
    Order,
    Plain,
    Explicit,
    Both,
    Child,
    Stringly,
    Open,
    NotAType,
    Mixed,
)


async def wizard_of(scene: type[Scene[Any]], storage: MemoryStorage | None = None) -> SceneWizard:
    registry = SceneRegistry(Router())
    registry.add(*SCENES)
    manager = ScenesManager(
        registry=registry,
        update_type="message",
        event=AsyncMock(),
        state=FSMContext(storage=storage or MemoryStorage(), key=KEY),
        data={},
    )
    return (await manager._get_scene(scene)).wizard


@pytest.mark.parametrize(
    ("scene", "expected"),
    [
        (Order, OrderForm),
        (Plain, None),
        (Explicit, Point),
        (Both, Point),
        (Child, OrderForm),
        (Stringly, None),
        (AnyScene, None),
        (DictScene, None),
        (Open, None),
        (NotAType, None),
        (Mixed, OrderForm),
        (Specialised, OrderForm),
    ],
)
async def test_data_type(scene, expected):
    assert (await wizard_of(scene))._data_type is expected


async def test_untyped_scene_keeps_dict_behaviour():
    wizard = await wizard_of(Plain)
    await wizard.set_data({"a": 1})
    assert await wizard.get_data() == {"a": 1}
    assert await wizard.update_data({"b": 2}, c=3) == {"a": 1, "b": 2, "c": 3}
    assert await wizard.update_data(a=5) == {"a": 5, "b": 2, "c": 3}
    await wizard.clear_data()
    assert await wizard.get_data() == {}


async def test_typed_scene_get_and_set():
    wizard = await wizard_of(Order)
    await wizard.set_data(OrderForm(item_id=7))
    form = await wizard.get_data()
    assert form == OrderForm(item_id=7)
    assert isinstance(form, OrderForm)
    assert await wizard.state.get_data() == {"item_id": 7, "qty": 1}

    await wizard.set_data({"item_id": 8})  # a mapping is stored as it is
    assert await wizard.get_data() == OrderForm(item_id=8)


async def test_typed_scene_update_data():
    wizard = await wizard_of(Order)
    await wizard.set_data({"item_id": 1})
    assert await wizard.update_data(qty=3) == OrderForm(item_id=1, qty=3)
    assert await wizard.update_data({"qty": 4}) == OrderForm(item_id=1, qty=4)
    assert await wizard.update_data({"qty": 4}, qty=5) == OrderForm(item_id=1, qty=4)
    assert await wizard.update_data(OrderForm(item_id=2)) == OrderForm(item_id=2, qty=4)
    assert await wizard.update_data() == OrderForm(item_id=2, qty=4)
    with pytest.raises(TypeError):
        await wizard.update_data(nope=1)
    with pytest.raises(TypeError):
        await wizard.update_data(OrderForm(item_id=3), qty=1)


async def test_typed_scene_dataclass():
    wizard = await wizard_of(Explicit)
    await wizard.set_data(Point(x=1))
    assert await wizard.get_data() == Point(x=1)
    assert await wizard.update_data(x=2) == Point(x=2)


async def test_invalid_stored_data_raises():
    wizard = await wizard_of(Order)
    await wizard.set_data({"qty": "many"})
    with pytest.raises(FSMDataError):
        await wizard.get_data()
    assert await wizard.state.get_data() == {"qty": "many"}  # the dict view stays readable


async def test_typed_and_untyped_scenes_share_the_data():
    storage = MemoryStorage()
    typed = await wizard_of(Order, storage)
    plain = await wizard_of(Plain, storage)
    await plain.update_data(item_id=1, extra="x")
    assert await typed.get_data() == OrderForm(item_id=1)  # keys the model lacks are ignored
    await typed.update_data(qty=9)
    assert await plain.get_data() == {"item_id": 1, "extra": "x", "qty": 9}


async def test_scene_data_attribute_is_the_type():
    assert Order.data is OrderForm
    assert Plain.data is None

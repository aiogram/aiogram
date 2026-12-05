import dataclasses
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

import pytest

from aiogram import Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.data import FSMDataError
from aiogram.fsm.data.adapters import AttrsAdapter, MsgspecAdapter, PydanticAdapter
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.converters import ConversionError, Converter
from tests.test_fsm.test_data import KEY, STORAGES, FakeRedis, _redis

pydantic = pytest.importorskip("pydantic")
attrs = pytest.importorskip("attrs")
msgspec = pytest.importorskip("msgspec")

WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(params=list(STORAGES))
def state(request) -> FSMContext:
    adapters = [PydanticAdapter(), AttrsAdapter(), MsgspecAdapter()]
    return FSMContext(STORAGES[request.param](), KEY, adapters=adapters)


# pydantic


class PAddress(pydantic.BaseModel):
    city: str


class PForm(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(strict=True, frozen=True)

    item_id: int
    qty: Annotated[int, pydantic.Field(gt=0)] = 1
    address: PAddress | None = None
    created: datetime | None = None
    price: Decimal = Decimal(0)
    note: str = pydantic.Field(default="", alias="noteText")


class TestPydantic:
    async def test_round_trip(self, state: FSMContext):
        form = PForm(item_id=1, address=PAddress(city="Kyiv"), created=WHEN, price=Decimal("1.5"))
        await state.set_data(form)
        assert await state.get_data(PForm) == form
        assert "noteText" in await state.get_data()

    async def test_typed_patch(self, state: FSMContext):
        await state.set_data(PForm(item_id=1))
        assert (await state.update_data(PForm, qty=3, note="hi")).qty == 3
        assert (await state.get_data())["noteText"] == "hi"
        assert (await state.update_data(PForm, address={"city": "Lviv"})).address == PAddress(
            city="Lviv"
        )
        with pytest.raises(ConversionError) as info:
            await state.update_data(PForm, qty=0, item_id="x")
        assert [error.loc for error in info.value.errors] == [("qty",), ("item_id",)]
        with pytest.raises(TypeError, match="PForm has no field 'nope'"):
            await state.update_data(PForm, nope=1)

    async def test_instance_patch_writes_fields_set(self, state: FSMContext):
        await state.set_data(PForm(item_id=1, qty=5, address=PAddress(city="Kyiv")))
        merged = await state.update_data(PForm(item_id=2))  # qty=1 is a default: not written
        assert (merged.item_id, merged.qty, merged.address) == (2, 5, PAddress(city="Kyiv"))

    async def test_error(self, state: FSMContext):
        await state.set_data({"item_id": "x", "other": 1})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(PForm)
        assert info.value.raw == {"item_id": "x", "other": 1}
        assert [error.loc for error in info.value.errors] == [("item_id",)]
        assert isinstance(info.value.__cause__, ConversionError)


# attrs


@attrs.define
class AAddress:
    city: str


@dataclasses.dataclass
class DPoint:
    x: int


@attrs.frozen
class AForm:
    item_id: int
    qty: int = attrs.field(default=1, validator=attrs.validators.gt(0))
    address: AAddress | None = None
    point: DPoint | None = None
    tags: list[str] = attrs.Factory(list)
    created: datetime | None = None
    derived: int = attrs.field(init=False, default=0)


class TestAttrs:
    async def test_round_trip(self, state: FSMContext):
        form = AForm(1, address=AAddress("Kyiv"), point=DPoint(2), tags=["a"], created=WHEN)
        await state.set_data(form)
        assert await state.get_data(AForm) == form
        assert "derived" not in await state.get_data()

    async def test_typed_patch(self, state: FSMContext):
        await state.set_data(AForm(1))
        assert (await state.update_data(AForm, qty=4)).qty == 4
        with pytest.raises(ConversionError):
            await state.update_data(AForm, qty="x")
        with pytest.raises(TypeError, match="does not record the fields set explicitly"):
            await state.update_data(AForm(2))

    async def test_error(self, state: FSMContext):
        await state.set_data({"item_id": 1, "qty": 0})  # the attrs validator rejects it
        with pytest.raises(FSMDataError) as info:
            await state.get_data(AForm)
        assert info.value.raw == {"item_id": 1, "qty": 0}

    async def test_redis_raw_path(self):
        storage = _redis()
        redis: FakeRedis = storage.redis  # type: ignore[assignment]
        state = FSMContext(storage, KEY, adapters=[AttrsAdapter()])
        await state.set_data(AForm(1, created=WHEN))
        assert redis.values  # written as JSON bytes
        assert await state.get_data(AForm) == AForm(1, created=WHEN)

    def test_schema_cached_and_private(self):
        adapter = AttrsAdapter()
        assert adapter.schema(AForm) is adapter.schema(AForm)
        assert "__aiogram_json__" not in vars(AForm)  # json_schema() still rejects attrs

    def test_unsupported_fields(self):
        @attrs.define
        class Private:
            _x: int

        @attrs.define
        class TakesSelf:
            x: int = attrs.Factory(lambda self: 1, takes_self=True)

        adapter = AttrsAdapter()
        with pytest.raises(TypeError, match="differs from the field name"):
            adapter.schema(Private)
        with pytest.raises(TypeError, match="takes_self"):
            adapter.schema(TakesSelf)

    def test_converter_hook_wins(self):
        class Upper(Converter):
            def to_json(self, value: Any) -> Any:
                return value.text.upper()

            def from_json(self, value: Any) -> Any:
                return Hooked(value.lower())

        @attrs.define
        class Hooked:
            text: str

            @staticmethod
            def __aiogram_converter__() -> Converter:
                return Upper()

        @attrs.define
        class Holder:
            value: Hooked

        schema = AttrsAdapter().schema(Holder)
        assert schema.dump(Holder(Hooked("a"))) == {"value": "A"}
        assert schema.load({"value": "B"}) == Holder(Hooked("b"))


# msgspec


class MAddress(msgspec.Struct, rename="camel"):
    city_name: str


class MForm(msgspec.Struct):
    item_id: int
    qty: Annotated[int, msgspec.Meta(gt=0)] = 1
    address: MAddress | None = None
    created: datetime | None = None
    price: Decimal = Decimal(0)


class MPatch(msgspec.Struct):
    item_id: int | msgspec.UnsetType = msgspec.UNSET
    qty: int | msgspec.UnsetType = msgspec.UNSET


class TestMsgspec:
    async def test_round_trip(self, state: FSMContext):
        form = MForm(1, address=MAddress("Kyiv"), created=WHEN, price=Decimal("1.5"))
        await state.set_data(form)
        assert await state.get_data(MForm) == form
        assert (await state.get_data())["address"] == {"cityName": "Kyiv"}

    async def test_typed_patch(self, state: FSMContext):
        await state.set_data(MForm(1))
        assert (await state.update_data(MForm, qty=3, created=WHEN)).created == WHEN
        with pytest.raises(ConversionError) as info:
            await state.update_data(MForm, qty=0)
        assert info.value.errors[0].loc == ("qty",)
        with pytest.raises(TypeError, match="MForm has no field 'nope'"):
            await state.update_data(MForm, nope=1)

    async def test_unset_patch(self, state: FSMContext):
        await state.set_data(MForm(1, qty=5))
        await state.update_data(MPatch(item_id=2))
        assert await state.get_data(MForm) == MForm(2, qty=5)

    async def test_error(self, state: FSMContext):
        await state.set_data({"item_id": "x"})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(MForm)
        assert info.value.raw == {"item_id": "x"}

    async def test_array_like(self):
        class Row(msgspec.Struct, array_like=True):
            x: int

        state = FSMContext(MemoryStorage(), KEY, adapters=[MsgspecAdapter()])
        with pytest.raises(TypeError, match="array_like"):
            await state.set_data(Row(1))


# shared


@pytest.mark.parametrize("adapter", [PydanticAdapter, AttrsAdapter, MsgspecAdapter])
def test_supports(adapter):
    assert not adapter().supports(DPoint)
    assert not adapter().supports(1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("adapter", "module"),
    [(PydanticAdapter, "pydantic"), (AttrsAdapter, "attrs"), (MsgspecAdapter, "msgspec")],
)
def test_missing_library(monkeypatch, adapter, module):
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ImportError, match=f"needs {module}: pip install {module}"):
        adapter()


async def test_dispatcher(bot):
    dp = Dispatcher(fsm_data_adapters=[PydanticAdapter()])
    state = dp.fsm.get_context(bot=bot, chat_id=1, user_id=1)
    await state.set_data(PForm(item_id=1))
    assert await state.get_data(PForm) == PForm(item_id=1)


def test_lazy_import():
    code = (
        "import sys, aiogram.fsm.data; before = set(sys.modules); "
        "import aiogram.fsm.data.adapters; "
        "new = set(sys.modules) - before; "
        "assert not {m.split('.')[0] for m in new} & {'pydantic', 'attrs', 'attr', 'msgspec'}, new"
    )
    subprocess.run([sys.executable, "-c", code], check=True)

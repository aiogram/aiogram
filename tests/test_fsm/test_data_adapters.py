import dataclasses
import importlib
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

import pytest

from aiogram import Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.data import FSMDataError, adapters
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
        assert "Expected `int`, got `str`" in str(info.value.__cause__)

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


async def test_dispatcher(bot):
    dp = Dispatcher(fsm_data_adapters=[PydanticAdapter()])
    state = dp.fsm.get_context(bot=bot, chat_id=1, user_id=1)
    await state.set_data(PForm(item_id=1))
    assert await state.get_data(PForm) == PForm(item_id=1)


def test_lazy_import():
    # the module imports with none of the libraries present (pydantic and attrs are already
    # loaded by aiogram itself and aiohttp, so they are blocked rather than looked for)
    code = (
        "import sys, aiogram.fsm.data\n"
        "for name in ('pydantic', 'attrs', 'attr', 'msgspec'):\n"
        "    sys.modules[name] = None\n"
        "from aiogram.fsm.data import adapters\n"
        "assert adapters.__all__ == ['AttrsAdapter', 'MsgspecAdapter', 'PydanticAdapter']\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.parametrize(
    ("module", "adapter"),
    [("pydantic", "PydanticAdapter"), ("attrs", "AttrsAdapter"), ("msgspec", "MsgspecAdapter")],
)
def test_missing_library(monkeypatch: pytest.MonkeyPatch, module: str, adapter: str):
    monkeypatch.setitem(sys.modules, module, None)
    monkeypatch.delitem(sys.modules, f"aiogram.fsm.data.adapters.{module}")
    with pytest.raises(ImportError, match=rf"^{adapter} needs {module}: pip install {module}$"):
        getattr(adapters, adapter)
    with pytest.raises(ImportError, match=rf"^{adapter} needs {module}: pip install {module}$"):
        importlib.import_module(f"aiogram.fsm.data.adapters.{module}")


def test_unknown_name():
    with pytest.raises(AttributeError, match="has no attribute 'Missing'"):
        adapters.Missing  # noqa: B018


class TestReviewRound:
    async def test_pydantic_patch_keeps_nested_aliases(self, state: FSMContext):
        class Address(pydantic.BaseModel):
            city_name: str = pydantic.Field(alias="cityName")

        class Form(pydantic.BaseModel):
            model_config = pydantic.ConfigDict(serialize_by_alias=True)
            address: Address | None = None

        await state.set_data(Form(address=Address(cityName="Kyiv")))
        patched = await state.update_data(Form, address=Address(cityName="Lviv"))
        assert patched.address == Address(cityName="Lviv")
        assert (await state.get_data())["address"] == {"cityName": "Lviv"}

    async def test_pydantic_patch_skips_default_factory(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            x: int = 0
            y: int = pydantic.Field(default_factory=lambda: 1 // 0)

        await state.set_data({"x": 1, "y": 1})
        assert (await state.update_data(Form, y=2)).y == 2

    async def test_msgspec_int_keys(self, state: FSMContext):
        class Counts(msgspec.Struct):
            counts: dict[int, int]

        await state.set_data(Counts({1: 2}))
        assert await state.get_data(Counts) == Counts({1: 2})
        stored = {1: 2} if state.storage.stores_objects else {"1": 2}
        assert await state.get_data() == {"counts": stored}

    async def test_msgspec_patch_ignores_omit_defaults(self, state: FSMContext):
        class Form(msgspec.Struct, omit_defaults=True):
            qty: int = 1

        await state.set_data({"qty": 5})
        assert await state.update_data(Form(qty=1)) == Form(qty=1)

    async def test_forbid_unknown_keys(self, state: FSMContext):
        class PStrict(pydantic.BaseModel):
            model_config = pydantic.ConfigDict(extra="forbid")
            x: int

        class MStrict(msgspec.Struct, forbid_unknown_fields=True, tag=True):
            x: int

        await state.set_data({"x": 1, "other": 2, "type": "MStrict"})
        assert await state.get_data(PStrict) == PStrict(x=1)
        assert await state.get_data(MStrict) == MStrict(x=1)

    async def test_pydantic_field_options(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            locked: int = pydantic.Field(0, frozen=True)
            hidden: str = pydantic.Field("", exclude=True)
            either: int = pydantic.Field(
                0, alias="e", validation_alias=pydantic.AliasChoices("e", "x")
            )
            note: str = pydantic.Field("", alias="noteText")

        assert (await state.update_data(Form, locked=1, hidden="h", either=2)).locked == 1
        assert await state.get_data() == {"locked": 1, "e": 2}  # exclude= is not stored
        with pytest.raises(ConversionError) as info:
            await state.update_data(Form, note=1)
        assert info.value.errors[0].loc == ("noteText",)  # the stored key, as on load

    def test_pydantic_alias_mismatch(self):
        class Ser(pydantic.BaseModel):
            x: int = pydantic.Field(0, serialization_alias="xx")

        class Val(pydantic.BaseModel):
            x: int = pydantic.Field(0, validation_alias="vx")

        class ByName(pydantic.BaseModel):
            model_config = pydantic.ConfigDict(populate_by_name=True)
            x: int = pydantic.Field(0, validation_alias="vx")

        adapter = PydanticAdapter()
        for model in (Ser, Val):
            with pytest.raises(TypeError, match="not supported"):
                adapter.dump(model())
        assert adapter.dump(ByName()) == {"x": 0}

    async def test_forbid_keeps_every_key_the_model_reads(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            model_config = pydantic.ConfigDict(extra="forbid", populate_by_name=True)
            qty: int = pydantic.Field(0, alias="q")
            either: int = pydantic.Field(
                0, alias="e", validation_alias=pydantic.AliasChoices("e", "x")
            )
            deep: int = pydantic.Field(
                0,
                alias="d",
                validation_alias=pydantic.AliasChoices("d", pydantic.AliasPath("p", 0)),
            )

        await state.set_data({"qty": 2, "x": 3, "p": [5], "other": 4})  # the dict API
        assert await state.get_data(Form) == Form(q=2, e=3, d=5)


class TestCodexRound:
    async def test_pydantic_json_field_round_trips(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            items: pydantic.Json[list[int]]

        await state.set_data(Form(items="[1,2]"))
        assert (await state.get_data(Form)).items == [1, 2]
        assert (await state.update_data(Form, items="[3]")).items == [3]
        assert (await state.get_data(Form)).items == [3]

    async def test_pydantic_extra_allow_ignores_other_keys(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            model_config = pydantic.ConfigDict(extra="allow")
            __pydantic_extra__: dict[str, int]
            qty: int = 0

        await state.set_data({"qty": 2, "other": "text"})
        form = await state.get_data(Form)
        assert form == Form(qty=2)
        assert form.model_extra == {}

    async def test_pydantic_computed_fields_not_stored(self, state: FSMContext):
        class Form(pydantic.BaseModel):
            qty: int = 0

            @pydantic.computed_field  # type: ignore[prop-decorator]
            @property
            def double(self) -> int:
                return self.qty * 2

        await state.set_data(Form(qty=2))
        assert await state.get_data() == {"qty": 2}
        assert (await state.get_data(Form)).double == 4

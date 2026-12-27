import copy
import dataclasses
import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from aiogram import Dispatcher
from aiogram.exceptions import DataNotDictLikeError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.data import FSMData, FSMDataError
from aiogram.fsm.storage.base import BaseStorage, StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.pymongo import PyMongoStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.utils.converters import ConversionError, Key, field
from tests.conftest import MinimalStorage

KEY = StorageKey(bot_id=42, chat_id=-1, user_id=1)


class Address(FSMData):
    city: str
    zip: str | None = None


class OrderForm(FSMData):
    item_id: int
    qty: int = 1
    address: Address | None = None
    tags: list[str] = []
    created: datetime | None = None


@dataclasses.dataclass
class Point:
    x: int
    tags: list[str] = dataclasses.field(default_factory=list)
    label: str = dataclasses.field(default="", init=False)


class FakeRedis:
    """A dict-backed redis client: GET / SET / DELETE, bytes values as redis-py returns."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}

    async def get(self, name: str) -> bytes | None:
        return self.values.get(name)

    async def set(self, name: str, value: str | bytes, ex: Any = None) -> None:
        self.values[name] = value.encode() if isinstance(value, str) else value

    async def delete(self, *names: str) -> None:
        for name in names:
            self.values.pop(name, None)


class FakeCollection:
    """A dict-backed mongo collection: the calls PyMongoStorage makes for data."""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}

    async def find_one(self, query: Mapping[str, Any]) -> dict[str, Any] | None:
        document = self.documents.get(query["_id"])
        return copy.deepcopy(document)

    async def update_one(self, filter: Mapping[str, Any], update: Mapping[str, Any], **_: Any):
        document = self.documents.setdefault(filter["_id"], {"_id": filter["_id"]})
        self._apply(document, update)

    async def find_one_and_update(
        self, filter: Mapping[str, Any], update: Mapping[str, Any], **_: Any
    ) -> dict[str, Any]:
        document = self.documents.setdefault(filter["_id"], {"_id": filter["_id"]})
        self._apply(document, update)
        return {k: v for k, v in copy.deepcopy(document).items() if k != "_id"}

    async def delete_one(self, filter: Mapping[str, Any]) -> None:
        self.documents.pop(filter["_id"], None)

    @staticmethod
    def _apply(document: dict[str, Any], update: Mapping[str, Any]) -> None:
        for path, value in update.get("$set", {}).items():
            if path.startswith("data."):
                document.setdefault("data", {})[path[5:]] = copy.deepcopy(value)
            else:
                document[path] = copy.deepcopy(value)
        for path in update.get("$unset", {}):
            document.pop(path, None)


def _redis() -> RedisStorage:
    return RedisStorage(redis=FakeRedis())  # type: ignore[arg-type]


def _mongo() -> PyMongoStorage:
    storage = PyMongoStorage(client=MagicMock())
    storage._collection = FakeCollection()  # type: ignore[assignment]
    return storage


STORAGES = {
    "memory": MemoryStorage,
    "redis": _redis,
    "mongo": _mongo,
    "minimal": MinimalStorage,
}


@pytest.fixture(params=list(STORAGES))
def state(request) -> FSMContext:
    return FSMContext(STORAGES[request.param](), KEY)


class Place(FSMData):
    lat: float
    lon: float


class Venue(FSMData):
    lat: float
    lon: float
    title: str


class Trip(FSMData):
    place: Place | Venue
    stops: list[Place | Venue] = []
    seen: list[Place] | list[Venue] | None = None
    day: int = 1


@dataclasses.dataclass
class TripRecord:
    place: Place | Venue | None = None


class TestFSMData:
    def test_frozen_keyword_only(self):
        form = OrderForm(item_id=1)
        with pytest.raises(dataclasses.FrozenInstanceError):
            form.qty = 2  # type: ignore[misc]
        with pytest.raises(TypeError):
            OrderForm(1)  # type: ignore[misc]
        with pytest.raises(TypeError, match="non-frozen"):

            class Mutable(OrderForm, frozen=False):
                pass

    def test_replace(self):
        form = OrderForm(item_id=1, tags=["a"])
        changed = form.replace(qty=2)
        assert changed == OrderForm(item_id=1, qty=2, tags=["a"])
        assert form.qty == 1
        assert repr(changed) == (
            "OrderForm(item_id=1, qty=2, address=None, tags=['a'], created=None)"
        )
        with pytest.raises(ConversionError):
            form.replace(qty="x")

    @pytest.mark.skipif(sys.version_info < (3, 13), reason="copy.replace is 3.13+")
    def test_copy_replace(self):
        assert copy.replace(OrderForm(item_id=1), qty=3).qty == 3  # noqa: TID251

    def test_mutable_default_isolation(self):
        first, second = OrderForm(item_id=1), OrderForm(item_id=2)
        first.tags.append("x")
        assert second.tags == []

    def test_slots(self):
        class Slotted(FSMData, slots=True):
            a: int

        assert not hasattr(Slotted(a=1), "__dict__")


class TestTypedContext:
    """D115 and the 04 §7 example; the same results on every storage."""

    async def test_04_example(self, state: FSMContext):
        await state.set_data({"item_id": 1, "extra": "x"})
        form = await state.get_data(OrderForm)
        assert form == OrderForm(item_id=1)

        patched = await state.update_data(OrderForm, qty=2)
        assert patched == OrderForm(item_id=1, qty=2)

        merged = await state.update_data(OrderForm(item_id=5))
        assert merged == OrderForm(item_id=5, qty=2)

        full = form.replace(
            qty=3,
            address=Address(city="Kyiv"),
            tags=["a", "b"],
            created=datetime(2026, 12, 1, 10, 30, tzinfo=UTC),
        )
        await state.set_data(full)
        assert await state.get_data(OrderForm) == full  # nested round trip
        data = await state.get_data()
        assert "extra" not in data  # set_data(model) writes the full model only
        assert data["qty"] == 3

    async def test_merge_only_set_fields(self, state: FSMContext):
        await state.set_data({"item_id": 1, "qty": 3, "extra": "x"})
        result = await state.update_data(OrderForm(item_id=5))
        assert result == OrderForm(item_id=5, qty=3)
        assert await state.get_data() == {"item_id": 5, "qty": 3, "extra": "x"}

    async def test_typed_patch_keeps_unrelated_keys(self, state: FSMContext):
        await state.set_data({"item_id": 1, "extra": "x"})
        await state.update_data(OrderForm, qty=4)
        assert await state.get_data() == {"item_id": 1, "qty": 4, "extra": "x"}

    async def test_typed_patch_errors_write_nothing(self, state: FSMContext):
        await state.set_data({"item_id": 1})
        with pytest.raises(ConversionError):
            await state.update_data(OrderForm, qty="x")
        with pytest.raises(TypeError, match="no field 'nope'"):
            await state.update_data(OrderForm, nope=1)
        assert await state.get_data() == {"item_id": 1}

    async def test_incomplete_patch_raises_after_write(self, state: FSMContext):
        with pytest.raises(FSMDataError) as info:
            await state.update_data(OrderForm, qty=2)
        assert info.value.raw == {"qty": 2}
        assert info.value.errors[0].loc == ("item_id",)
        assert await state.get_data() == {"qty": 2}

    async def test_instance_with_kwargs(self, state: FSMContext):
        with pytest.raises(TypeError, match="no keyword arguments"):
            await state.update_data(OrderForm(item_id=1), qty=2)

    async def test_fsm_data_error(self, state: FSMContext):
        await state.set_data({"item_id": "x", "qty": 1})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(OrderForm)
        error = info.value
        assert error.tp is OrderForm
        assert error.raw == {"item_id": "x", "qty": 1}
        assert [e.loc for e in error.errors] == [("item_id",)]
        assert str(error).startswith("stored FSM data does not load into OrderForm: ")
        assert isinstance(error.__cause__, ConversionError)

    async def test_empty_storage_uses_defaults(self, state: FSMContext):
        class Defaults(FSMData):
            n: int = 0

        assert await state.get_data(Defaults) == Defaults()

    async def test_dataclass(self, state: FSMContext):
        await state.set_data(Point(x=1, tags=["a"]))
        assert await state.get_data(Point) == Point(x=1, tags=["a"])
        assert await state.update_data(Point, x=2) == Point(x=2, tags=["a"])
        with pytest.raises(TypeError, match="does not record the fields set"):
            await state.update_data(Point(x=3))
        await state.set_data({"x": "bad"})
        with pytest.raises(FSMDataError):
            await state.get_data(Point)
        await state.set_data({})
        with pytest.raises(FSMDataError):
            await state.get_data(Point)

    async def test_dict_api_unchanged(self, state: FSMContext):
        assert await state.update_data({"a": 1}, b=2) == {"a": 1, "b": 2}
        assert await state.update_data() == {"a": 1, "b": 2}
        assert await state.get_data() == {"a": 1, "b": 2}

    async def test_renamed_key(self, state: FSMContext):
        class Renamed(FSMData):
            count: Annotated[int, Key("n", load=("old_n",))] = 0

        await state.set_data({"old_n": 3})
        assert await state.get_data(Renamed) == Renamed(count=3)
        await state.update_data(Renamed, count=4)
        assert (await state.get_data())["n"] == 4

    async def test_init_false_field(self, state: FSMContext):
        class Computed(FSMData):
            a: int
            b: int = field(default=0, init=False)

        await state.set_data(Computed(a=1))
        assert (await state.get_data(Computed)).a == 1

    async def test_union_of_models(self, state: FSMContext):
        place, venue = Place(lat=1, lon=2), Venue(lat=1, lon=2, title="t")
        trip = Trip(place=venue, stops=[place, venue], seen=[venue])
        await state.set_data(trip)
        assert await state.get_data(Trip) == trip
        assert await state.update_data(Trip, day=2) == trip.replace(day=2)
        assert await state.update_data(Trip, place=place) == trip.replace(place=place, day=2)

    async def test_union_of_models_in_a_dataclass(self, state: FSMContext):
        record = TripRecord(place=Venue(lat=1, lon=2, title="t"))
        await state.set_data(record)
        assert await state.get_data(TripRecord) == record

    @pytest.mark.parametrize("state", ["redis", "mongo", "minimal"], indirect=True)
    async def test_union_of_models_with_a_removed_field(self, state: FSMContext):
        await state.set_data({"place": {"lat": 1.0, "lon": 2.0, "removed": 1}})
        assert await state.get_data(Trip) == Trip(place=Place(lat=1, lon=2))


class TestStoredShape:
    async def test_json_shaped_on_remote(self):
        form = OrderForm(
            item_id=1, address=Address(city="K"), created=datetime(2026, 1, 1, tzinfo=UTC)
        )
        expected = {
            "item_id": 1,
            "qty": 1,
            "address": {"city": "K", "zip": None},
            "tags": [],
            "created": "2026-01-01T00:00:00+00:00",
        }
        for factory in (_redis, _mongo, MinimalStorage):
            state = FSMContext(factory(), KEY)
            await state.set_data(form)
            assert await state.get_data() == expected

    async def test_objects_in_memory(self):
        state = FSMContext(MemoryStorage(), KEY)
        created = datetime(2026, 1, 1, tzinfo=UTC)
        await state.set_data(OrderForm(item_id=1, address=Address(city="K"), created=created))
        data = await state.get_data()
        assert data["created"] == created
        assert data["address"] == Address(city="K")
        await state.update_data(OrderForm, created=None)
        assert (await state.get_data())["created"] is None

    async def test_memory_copies(self):
        state = FSMContext(MemoryStorage(), KEY)
        tags = ["a"]
        form = OrderForm(item_id=1, tags=tags)
        await state.set_data(form)
        tags.append("b")  # the model shares the list it was given, the storage does not
        loaded = await state.get_data(OrderForm)
        assert loaded.tags == ["a"]
        loaded.tags.append("c")
        assert (await state.get_data())["tags"] == ["a"]
        patch = ["p"]
        await state.update_data(OrderForm, tags=patch)
        patch.append("q")
        assert (await state.get_data())["tags"] == ["p"]

    async def test_memory_rejects_json_shaped_values(self):
        state = FSMContext(MemoryStorage(), KEY)
        await state.set_data({"item_id": 1, "created": "2026-01-01T00:00:00"})
        with pytest.raises(FSMDataError):
            await state.get_data(OrderForm)

    async def test_memory_dataclass_bad_value(self):
        state = FSMContext(MemoryStorage(), KEY)
        await state.set_data({"x": "bad"})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(Point)
        assert info.value.errors[0].loc == ("x",)


class TestReviewRound:
    """Codex review of the first commit: the python-mode load follows the JSON load."""

    async def test_init_false_value_kept(self, state: FSMContext):
        class Tracked(FSMData):
            a: int
            id: UUID = field(default_factory=uuid4, init=False)

        form = Tracked(a=1)
        await state.set_data(form)
        assert (await state.get_data(Tracked)).id == form.id

    async def test_dataclass_checked_before_post_init(self, state: FSMContext):
        @dataclasses.dataclass
        class Next:
            count: int
            following: int = dataclasses.field(init=False)

            def __post_init__(self) -> None:
                self.following = self.count + 1

        await state.set_data({"count": "bad"})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(Next)
        assert info.value.errors[0].loc == ("count",)
        await state.set_data({"count": 1})
        assert (await state.get_data(Next)).following == 2


class TestCodeReviewRound:
    """/code-review high of the first commit."""

    @pytest.mark.parametrize("stored", [b"{bad", b"null", b"[1]"])
    async def test_raw_read_of_corrupt_data(self, stored: bytes):
        storage = _redis()
        storage.redis.values[storage.key_builder.build(KEY, "data")] = stored
        with pytest.raises(FSMDataError) as info:
            await FSMContext(storage, KEY).get_data(OrderForm)
        assert info.value.raw == {}

    async def test_raw_paths_respect_overrides(self):
        class Audited(RedisStorage):
            async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
                await super().set_data(key, {**data, "audited": True})

            async def get_data(self, key: StorageKey) -> dict[str, Any]:
                return {**await super().get_data(key), "seen": True}

        storage = Audited(redis=FakeRedis())  # type: ignore[arg-type]
        assert not storage._raw_reads
        assert not storage._raw_writes
        state = FSMContext(storage, KEY)
        await state.set_data(OrderForm(item_id=1))
        assert (await state.get_data())["audited"] is True
        assert await state.get_data(OrderForm) == OrderForm(item_id=1)

    async def test_non_mapping_without_adapter_keeps_3x_path(self, state: FSMContext):
        with pytest.raises(DataNotDictLikeError):
            await state.set_data([("a", 1)])
        assert await state.update_data([("a", 1)]) == {"a": 1}

    async def test_mapping_type_adapter(self):
        class Box(dict):
            pass

        adapter = RecordingAdapter(Box)
        state = FSMContext(MemoryStorage(), KEY, adapters=[adapter])
        await state.set_data(Box(a=1))
        await state.update_data(Box(b=2))
        assert adapter.calls == ["dump:False", "dump:True", "load:python"]
        assert await state.set_data({"plain": 1}) is None  # a dict never asks the adapters
        assert len(adapter.calls) == 3


class TestRedisRaw:
    async def test_reads_and_writes_bytes(self):
        storage = _redis()
        state = FSMContext(storage, KEY)
        await state.set_data(OrderForm(item_id=1, qty=2))
        stored = storage.redis.values[storage.key_builder.build(KEY, "data")]
        assert json.loads(stored) == {
            "item_id": 1,
            "qty": 2,
            "address": None,
            "tags": [],
            "created": None,
        }
        storage.get_data = None  # type: ignore[assignment]  # the typed read must not use it
        assert await state.get_data(OrderForm) == OrderForm(item_id=1, qty=2)

    async def test_error_raw_is_dict(self):
        storage = _redis()
        state = FSMContext(storage, KEY)
        await storage.set_data(KEY, {"item_id": "x"})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(OrderForm)
        assert info.value.raw == {"item_id": "x"}

    async def test_error_on_empty(self):
        with pytest.raises(FSMDataError) as info:
            await FSMContext(_redis(), KEY).get_data(OrderForm)
        assert info.value.raw == {}

    async def test_custom_json_uses_dict_path(self):
        def dumps(data: Any) -> str:  # not the stdlib function: the dict path
            return json.dumps(data)

        storage = RedisStorage(redis=FakeRedis(), json_dumps=dumps)  # type: ignore[arg-type]
        state = FSMContext(storage, KEY)
        await state.set_data(OrderForm(item_id=1))
        assert await state.get_data(OrderForm) == OrderForm(item_id=1)

    async def test_decimal(self):
        class Money(FSMData):
            amount: Decimal

        state = FSMContext(_redis(), KEY)
        await state.set_data(Money(amount=Decimal("1.10")))
        assert (await state.get_data(Money)).amount == Decimal("1.10")


class RecordingAdapter:
    """A user adapter that records its calls."""

    def __init__(self, claim: type) -> None:
        self.claim = claim
        self.calls: list[str] = []

    def supports(self, tp: type) -> bool:
        return isinstance(tp, type) and issubclass(tp, self.claim)

    def load(self, tp: type, data: Mapping[str, Any], *, mode: str = "json") -> Any:
        self.calls.append(f"load:{mode}")
        if "bad" in data:
            raise ValueError("bad data")
        if "crash" in data:
            raise RuntimeError("bug")
        return tp(**data)

    def dump(self, obj: Any, *, exclude_unset: bool = False, mode: str = "json") -> dict:
        self.calls.append(f"dump:{exclude_unset}")
        return dict(vars(obj))

    def dump_fields(self, tp: type, values: Mapping[str, Any], *, mode: str = "json") -> dict:
        self.calls.append("dump_fields")
        return dict(values)


class Plain:
    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Plain) and vars(self) == vars(other)

    __hash__ = None  # type: ignore[assignment]


class TestAdapters:
    async def test_user_adapter(self):
        adapter = RecordingAdapter(Plain)
        state = FSMContext(MemoryStorage(), KEY, adapters=[adapter])
        await state.set_data(Plain(a=1))
        assert await state.get_data(Plain) == Plain(a=1)
        assert await state.update_data(Plain, b=2) == Plain(a=1, b=2)
        assert await state.update_data(Plain(c=3)) == Plain(a=1, b=2, c=3)
        assert adapter.calls == [
            "dump:False",
            "load:python",
            "dump_fields",
            "load:python",
            "dump:True",
            "load:python",
        ]

    async def test_user_adapter_first(self):
        adapter = RecordingAdapter(FSMData)
        state = FSMContext(_redis(), KEY, adapters=[adapter])
        await state.set_data({"item_id": 1})
        await state.get_data(OrderForm)
        await state.set_data(OrderForm(item_id=1))
        assert adapter.calls == ["load:json", "dump:False"]

    async def test_errors(self):
        state = FSMContext(MemoryStorage(), KEY, adapters=[RecordingAdapter(Plain)])
        await state.set_data({"bad": 1})
        with pytest.raises(FSMDataError) as info:
            await state.get_data(Plain)
        assert info.value.errors == []
        assert info.value.raw == {"bad": 1}
        await state.set_data({"crash": 1})
        with pytest.raises(RuntimeError):  # not data: not wrapped
            await state.get_data(Plain)

    async def test_unsupported(self):
        state = FSMContext(MemoryStorage(), KEY)
        with pytest.raises(TypeError, match=r"no FSM data adapter supports Plain"):
            await state.get_data(Plain)
        with pytest.raises(TypeError, match=r"no FSM data adapter supports Plain"):
            await state.update_data(Plain, a=1)

    async def test_dispatcher_wiring(self, bot):
        adapter = RecordingAdapter(Plain)
        dp = Dispatcher(fsm_data_adapters=[adapter])
        assert "fsm_data_adapters" not in dp.workflow_data
        context = dp.fsm.get_context(bot=bot, chat_id=1, user_id=1)
        assert context.adapters == (adapter,)
        assert Dispatcher().fsm.get_context(bot=bot, chat_id=1, user_id=1).adapters == ()


def test_stores_objects_flag():
    assert MemoryStorage.stores_objects
    assert not BaseStorage.stores_objects
    assert not RedisStorage.stores_objects

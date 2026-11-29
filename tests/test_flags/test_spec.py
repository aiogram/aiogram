from __future__ import annotations

import pytest
from magic_filter import F

from aiogram import Router, flag_spec, flags
from aiogram.dispatcher.event.handler import HandlerObject
from aiogram.dispatcher.flags import _SPECS, FlagSpec, check_flags, get_flag, normalize_flags


@pytest.fixture(autouse=True)
def restore_registry():
    saved = dict(_SPECS)
    yield
    _SPECS.clear()
    _SPECS.update(saved)


@flag_spec
class Throttle:
    rate: float
    key: str = "user"


class TestRegistry:
    def test_names(self):
        @flag_spec
        class RateLimit: ...

        @flag_spec
        class HTTPCache: ...

        @flag_spec
        class _Hidden: ...

        @flag_spec(name="custom")
        class Other: ...

        assert {RateLimit.__flag_name__, HTTPCache.__flag_name__} == {"rate_limit", "http_cache"}
        assert _Hidden.__flag_name__ == "hidden"  # `_x` would be unreachable as `flags._x`
        assert Other.__flag_name__ == "custom"

    def test_collision(self):
        with pytest.raises(ValueError, match="already registered"):

            @flag_spec(name="throttle")
            class Again:
                rate: float

    def test_frozen_dataclass(self):
        with pytest.raises(AttributeError):
            Throttle(rate=1).rate = 2  # type: ignore[misc]
        assert Throttle(rate=1) == Throttle(rate=1, key="user")

    def test_own_call_kept(self):
        @flag_spec
        class Own:
            def __call__(self) -> str:
                return "own"

        assert Own()() == "own"

    def test_base_class(self):
        @flag_spec
        class Based(FlagSpec):
            rate: float

        @Based(rate=1)
        def handler(): ...

        assert get_flag({"handler": HandlerObject(callback=handler)}, Based) == Based(rate=1)


class TestUsage:
    def test_decorator(self):
        @Throttle(rate=1)
        @flags.other
        def handler(): ...

        assert handler.aiogram_flag == {"other": True, "throttle": Throttle(rate=1)}
        assert HandlerObject(callback=handler).flags["throttle"] == Throttle(rate=1)

    def test_router_list(self):
        assert Router(flags=[Throttle(rate=2)]).flags == {"throttle": Throttle(rate=2)}
        assert Router(flags={"a": 1}).flags == {"a": 1}
        assert Router().flags == {}

    def test_router_list_rejects_non_spec(self):
        with pytest.raises(TypeError, match="flag spec instance"):
            normalize_flags(["throttle"])

        class Plain:
            __flag_name__ = "throttle"

        with pytest.raises(TypeError, match="flag spec instance"):
            normalize_flags([Plain()])

    def test_generator_validates(self):
        with pytest.raises(TypeError):
            flags.throttle(rat=1)
        with pytest.raises(TypeError):
            flags.throttle()  # `rate` is required
        with pytest.raises(TypeError, match="expects Throttle"):
            flags.throttle(5)

        @flags.throttle(rate=1)
        def handler(): ...

        assert handler.aiogram_flag == {"throttle": Throttle(rate=1)}

    def test_generator_spec_forms(self):
        @flag_spec
        class Mark:
            on: bool = True

        @flags.mark
        def bare(): ...

        @flags.mark(Mark(on=False))
        def instance(): ...

        @flags.mark({"on": False})
        def mapping(): ...

        assert bare.aiogram_flag["mark"] == Mark()
        assert instance.aiogram_flag["mark"] == Mark(on=False)
        assert mapping.aiogram_flag["mark"] == Mark(on=False)

    def test_unknown_names_stay_plain(self):
        @flags.unknown(rate=1)
        def handler(): ...

        assert handler.aiogram_flag["unknown"].rate == 1


class TestGetFlag:
    data = {"handler": HandlerObject(callback=lambda: None, flags={"throttle": Throttle(rate=1)})}

    def test_by_class_and_name(self):
        assert get_flag(self.data, Throttle) == Throttle(rate=1)
        assert get_flag(self.data, "throttle") == Throttle(rate=1)

    def test_missing(self):
        assert get_flag({}, Throttle) is None
        assert get_flag({}, Throttle, default=Throttle(rate=3)) == Throttle(rate=3)

    def test_wrong_type(self):
        data = {"handler": HandlerObject(callback=lambda: None, flags={"throttle": {"rate": 1}})}
        with pytest.raises(TypeError, match="not Throttle"):
            get_flag(data, Throttle)

    def test_not_a_spec(self):
        with pytest.raises(TypeError, match="not a flag spec"):
            get_flag(self.data, dict)

    def test_check_flags(self):
        assert check_flags(self.data, F.throttle.rate == 1)

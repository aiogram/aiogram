import functools
import inspect
import sys
import threading
import typing
import warnings
from collections.abc import Iterator, Mapping
from types import SimpleNamespace
from typing import Annotated, Any

import pytest
from typing_extensions import TypeAliasType

from aiogram import Dispatcher, Router
from aiogram.dispatcher import di
from aiogram.dispatcher.di import SCOPE_KEY, Binder, ResolveScope, bind
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.dispatcher.event.handler import CallableObject, FilterObject, HandlerObject
from aiogram.dispatcher.snapshot import SnapshotHolder
from aiogram.dispatcher.table import compile_filter, compile_table, execute
from aiogram.filters import Filter
from aiogram.filters.execution import SyncFilterMode, blocking
from aiogram.types import ErrorEvent, Message
from tests.mocked_bot import MockedBot
from tests.test_dispatcher import di_future_annotations as future
from tests.test_dispatcher.test_table import update


class Answer:
    def __repr__(self) -> str:
        return "Answer()"


class Other:
    pass


class Resolved:
    def __init__(self, value: Any, scopes: list[Any]) -> None:
        self.value = value
        self.scopes = scopes

    async def resolve(self, scope: ResolveScope, data: Mapping[str, Any]) -> Any:
        self.scopes.append(scope)
        return self.value


class AnswerResolver:
    def __init__(self, value: Any = 42, marker: type = Answer, name: str = "answers") -> None:
        self.value = value
        self.marker = marker
        self.name = name
        self.scopes: list[Any] = []
        self.claims: list[tuple[inspect.Parameter, Any, Any]] = []

    def claim(self, param: inspect.Parameter, annotation: Any, marker: Any) -> Resolved | None:
        if not isinstance(marker, self.marker):
            return None
        self.claims.append((param, annotation, marker))
        return Resolved(self.value, self.scopes)

    def __repr__(self) -> str:
        return f"<{self.name}>"


AnswerInt = Annotated[int, Answer()]


@pytest.fixture
def holders() -> Iterator[list[SnapshotHolder]]:
    made: list[SnapshotHolder] = []
    yield made
    for holder in made:
        holder.close()


def dispatcher(*resolvers: Any) -> Dispatcher:
    dp = Dispatcher(disable_fsm=True)
    dp.param_resolvers.extend(resolvers)
    return dp


class TestRegistration:
    def test_no_annotations_records_nothing(self):
        async def handler(event: Message, bot: Any) -> None: ...

        assert CallableObject(handler).annotated is None
        assert CallableObject(lambda event, **kwargs: None).annotated is None

    def test_annotated_and_string_annotations_are_recorded_unevaluated(self):
        async def handler(event: "Message", answer: AnswerInt, *args: AnswerInt) -> None: ...

        annotated = CallableObject(handler).annotated
        assert annotated is not None
        assert [(index, param.name) for index, param in annotated.params] == [
            (0, "event"),
            (1, "answer"),
        ]
        assert annotated._evaluated is None

    def test_recorded_parameters_do_not_change_equality(self):
        async def handler(event: Any, value: "int") -> None: ...

        assert CallableObject(handler) == CallableObject(handler)


class TestBind:
    def test_nothing_without_resolvers_or_markers(self):
        async def plain(event: Any, value: int) -> None: ...

        async def marked(event: Any, value: AnswerInt) -> None: ...

        assert bind(CallableObject(plain), (AnswerResolver(),)) == ()
        assert bind(CallableObject(marked), ()) == ()

    def test_unclaimed_marker_is_by_name(self):
        async def handler(event: Any, value: Annotated[int, "a doc string"]) -> None: ...

        assert bind(CallableObject(handler), (AnswerResolver(),)) == ()

    def test_claim_gets_parameter_type_and_marker(self):
        marker = Answer()

        async def handler(event: Any, *, value: Annotated[int, "doc", marker]) -> None: ...

        resolver = AnswerResolver()
        ((name, resolved),) = bind(CallableObject(handler), (resolver,))
        ((param, annotation, claimed),) = resolver.claims
        assert name == "value"
        assert isinstance(resolved, Resolved)
        assert param.name == "value"
        assert param.annotation == Annotated[int, "doc", marker]
        assert annotation is int
        assert claimed is marker

    def test_first_resolver_wins_a_marker(self):
        async def handler(event: Any, value: AnswerInt) -> None: ...

        first, second = AnswerResolver(1, name="first"), AnswerResolver(2, name="second")
        ((_, resolved),) = bind(CallableObject(handler), (first, second))
        assert resolved.value == 1
        assert second.claims == []

    def test_two_claimed_markers_raise_naming_both_resolvers(self):
        async def conflicted(event: Any, value: Annotated[int, Answer(), Other()]) -> None: ...

        with pytest.raises(TypeError) as error:
            bind(
                CallableObject(conflicted),
                (AnswerResolver(name="answers"), AnswerResolver(marker=Other, name="others")),
            )
        message = str(error.value)
        assert "'value'" in message
        assert (
            "test_two_claimed_markers_raise_naming_both_resolvers.<locals>.conflicted" in message
        )
        assert "Answer() by <answers> and " in message
        assert "by <others>" in message

    def test_one_resolver_claiming_two_markers_names_the_markers(self):
        async def stacked(event: Any, value: Annotated[int, Answer(), Answer()]) -> None: ...

        with pytest.raises(
            TypeError, match="Answer\\(\\) by <answers> and Answer\\(\\) by <answers>"
        ):
            bind(CallableObject(stacked), (AnswerResolver(),))

    def test_two_markers_one_claimed_is_fine(self):
        async def handler(event: Any, value: Annotated[int, Answer(), Other()]) -> None: ...

        assert len(bind(CallableObject(handler), (AnswerResolver(),))) == 1

    def test_positional_only_claim_raises(self):
        async def positional(event: Any, value: AnswerInt, /) -> None: ...

        with pytest.raises(TypeError, match=r"'value' of .*positional\b.*positional-only"):
            bind(CallableObject(positional), (AnswerResolver(),))

    def test_claimed_event_parameter_raises(self):
        async def handler(event: Annotated[Message, Answer()]) -> None: ...

        with pytest.raises(TypeError, match="'event' of .*handler.*receives the event"):
            bind(CallableObject(handler), (AnswerResolver(),))

    def test_first_keyword_only_parameter_may_be_claimed(self):
        async def handler(*, value: AnswerInt) -> None: ...

        assert len(bind(CallableObject(handler), (AnswerResolver(),))) == 1

    def test_evaluation_is_cached_on_the_registered_object(self):
        async def handler(event: Any, value: "AnswerInt") -> None: ...

        handler_object = HandlerObject(handler)
        bind(handler_object, (AnswerResolver(),))
        evaluated = handler_object.annotated._evaluated  # type: ignore[union-attr]
        assert evaluated is not None
        bind(handler_object, (AnswerResolver(),))
        assert handler_object.annotated._evaluated is evaluated  # type: ignore[union-attr]

    def test_binder_records_a_claim(self):
        async def plain(event: Any) -> None: ...

        async def marked(event: Any, value: AnswerInt) -> None: ...

        binder = Binder((AnswerResolver(),))
        binder.bind(CallableObject(plain))
        assert not binder.claimed
        binder.bind(CallableObject(marked))
        assert binder.claimed


class TestAnnotations:
    def test_stringized_annotations(self):
        resolver = AnswerResolver(marker=future.Answer)
        plan = dict(bind(CallableObject(future.handler), (resolver,)))

        # TYPE_CHECKING-only Decimal still finds its marker; `| None` and an unresolvable
        # marker are not claimed
        assert sorted(plan) == ["alias", "direct", "hidden", "qualified", "quoted"]
        types = {param.name: annotation for param, annotation, _ in resolver.claims}
        assert types["hidden"].__forward_arg__ == "Decimal"
        assert types["qualified"].__forward_arg__ == "decimal.Decimal | None"
        assert types["quoted"] is int

    def test_marker_local_to_a_function_is_by_name(self):
        resolver = AnswerResolver(marker=future.Answer)
        assert bind(CallableObject(future.factory()), (resolver,)) == ()

    def test_explicit_forward_ref(self):
        async def handler(event: Any, value: typing.ForwardRef("AnswerInt")) -> None:  # type: ignore[valid-type]
            ...

        assert len(bind(CallableObject(handler), (AnswerResolver(),))) == 1

    @pytest.mark.skipif(sys.version_info < (3, 14), reason="lazy annotations (PEP 649)")
    def test_lazy_annotations(self):
        namespace: dict[str, Any] = {"Annotated": Annotated, "Answer": Answer}
        exec(  # noqa: S102 - a NameError at definition before 3.14
            "async def handler(event, hidden: Annotated[NotDefined, Answer()],"
            " broken: Annotated[int, NotDefined()]): ...",
            namespace,
        )
        resolver = AnswerResolver()
        assert [name for name, _ in bind(CallableObject(namespace["handler"]), (resolver,))] == [
            "hidden"
        ]
        assert resolver.claims[0][1].__forward_arg__ == "NotDefined"

    @pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 syntax")
    def test_lazy_alias_that_does_not_evaluate_registers_and_is_by_name(self):
        namespace: dict[str, Any] = {}
        exec(  # noqa: S102 - PEP 695 syntax, a SyntaxError on 3.11
            "type Lazy = NotDefined\nasync def handler(event, value: Lazy): ...", namespace
        )
        handler_object = HandlerObject(namespace["handler"])
        assert handler_object.annotated is not None
        assert bind(handler_object, (AnswerResolver(),)) == ()

    def test_pep_695_alias(self):
        Alias = TypeAliasType("Alias", Annotated[int, Answer()])

        async def handler(event: Any, value: Alias) -> None:  # type: ignore[valid-type]
            ...

        assert len(bind(CallableObject(handler), (AnswerResolver(),))) == 1

    def test_alias_of_a_plain_type_is_by_name(self):
        Alias = TypeAliasType("Alias", int)

        async def handler(event: Any, value: Alias) -> None:  # type: ignore[valid-type]
            ...

        assert bind(CallableObject(handler), (AnswerResolver(),)) == ()

    @pytest.mark.parametrize(
        "make",
        [
            pytest.param(lambda f: functools.partial(f, 1), id="partial"),
            pytest.param(lambda f: functools.wraps(f)(functools.partial(f)), id="wraps"),
        ],
    )
    def test_wrapped_callables_find_the_module(self, make: Any):
        def target(first: Any, event: Any, value: "AnswerInt") -> Any: ...

        assert len(bind(CallableObject(make(target)), (AnswerResolver(),))) == 1

    def test_methods_and_callable_objects_find_the_module(self):
        class Target:
            def method(self, event: Any, value: "AnswerInt") -> None: ...

            async def __call__(self, event: Any, value: "AnswerInt") -> None: ...

        assert len(bind(CallableObject(Target().method), (AnswerResolver(),))) == 1
        assert len(bind(CallableObject(Target()), (AnswerResolver(),))) == 1

    def test_class_based_handler_finds_the_module(self):
        class ClassHandler:
            def __init__(self, event: Any, value: "AnswerInt") -> None: ...

        assert len(bind(CallableObject(ClassHandler), (AnswerResolver(),))) == 1

    def test_inherited_signature_uses_the_defining_module(self):
        class SubFilter(future.BaseFilter):  # defined here, signature from the other module
            pass

        resolver = AnswerResolver(marker=future.Answer)
        instance = object.__new__(SubFilter)
        assert len(bind(CallableObject(instance), (resolver,))) == 1
        assert len(bind(CallableObject(SubFilter), (resolver,))) == 1

    def test_rebuild_failure_is_by_name(self):
        # A tuple is not a type: Annotated raises, so the rebuild fails too (on 3.11 so does
        # `Annotated[5, m]`)
        assert di._evaluate_source("Annotated[(1, 2), 5]", {"Annotated": Annotated}) is None

    def test_leading_whitespace_in_a_string_annotation(self):
        async def handler(event: Any, value: " AnswerInt") -> None: ...  # noqa: F722

        assert len(bind(CallableObject(handler), (AnswerResolver(),))) == 1

    def test_evaluation_does_not_write_into_the_module(self):
        namespace = {"Annotated": Annotated, "Answer": Answer}
        evaluated = di._evaluate_source("Annotated[Missing, (marker := Answer())]", namespace)
        assert typing.get_origin(evaluated) is Annotated
        assert "marker" not in namespace

    def test_callable_without_a_module_has_no_namespace(self):
        assert di._globals(SimpleNamespace(__module__=None)) == {}

    def test_unparsable_string_is_by_name(self):
        async def handler(event: Any, value: "not valid python (") -> None: ...  # noqa: F722

        assert bind(CallableObject(handler), (AnswerResolver(),)) == ()

    def test_unresolvable_non_annotated_string_is_by_name(self):
        async def handler(
            event: Any,
            value: "Missing[int, Answer()]",  # noqa: F821
            other: "Missing",  # noqa: F821
            mapping: "dict[str, Missing]",  # noqa: F821
        ) -> None: ...

        assert bind(CallableObject(handler), (AnswerResolver(),)) == ()


class TestDispatch:
    async def test_handler_filter_and_filter_class_get_the_value(self, bot: MockedBot):
        seen: dict[str, Any] = {}

        async def function_filter(message: Message, answer: AnswerInt) -> bool:
            seen["function filter"] = answer
            return True

        class AnswerFilter(Filter):
            async def __call__(self, message: Message, answer: AnswerInt) -> bool:
                seen["Filter.__call__"] = answer
                return True

        async def root_filter(message: Message, answer: AnswerInt) -> bool:
            seen["root filter"] = answer
            return True

        resolver = AnswerResolver()
        dp = dispatcher(resolver)
        dp.message.filter(root_filter)

        @dp.message(function_filter, AnswerFilter())
        async def handler(message: Message, answer: AnswerInt) -> int:
            return answer

        assert await dp.feed_update(bot, update()) == 42
        assert seen == {"function filter": 42, "Filter.__call__": 42, "root filter": 42}
        # One scope for the whole update
        assert len(resolver.scopes) == 4
        assert len({id(scope) for scope in resolver.scopes}) == 1
        assert isinstance(resolver.scopes[0], ResolveScope)

        await dp.feed_update(bot, update())
        assert resolver.scopes[4] is not resolver.scopes[0]

    async def test_resolver_wins_over_data_and_kwargs_get_both(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver())

        @dp.message()
        async def handler(message: Message, answer: AnswerInt, **kwargs: Any) -> Any:
            return answer, kwargs

        answer, kwargs = await dp.feed_update(bot, update(), answer="from data", extra=1)
        assert answer == 42
        assert kwargs["extra"] == 1
        assert isinstance(kwargs[SCOPE_KEY], ResolveScope)

    async def test_unclaimed_parameters_keep_the_by_name_lookup(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver())

        @dp.message()
        async def handler(
            message: Message, answer: AnswerInt, doc: Annotated[str, "doc"], extra: int
        ) -> Any:
            return answer, doc, extra

        assert await dp.feed_update(bot, update(), doc="d", extra=1) == (42, "d", 1)

    async def test_no_claims_keep_the_plain_path_and_no_scope(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver())

        @dp.message()
        async def handler(message: Message, **kwargs: Any) -> Any:
            return kwargs

        table = compile_table(dp)
        assert not table.resolves
        assert table.param_resolvers == tuple(dp.param_resolvers)
        assert (
            table.by_event["message"].candidates[0].call
            == table.by_event["message"].candidates[0].handler.call_event
        )
        assert SCOPE_KEY not in await dp.feed_update(bot, update())

    async def test_sync_callables_resolve_on_the_loop(self, bot: MockedBot):
        loop_thread = threading.get_ident()
        threads: dict[str, int] = {}

        class LoopResolver(AnswerResolver):
            def claim(self, param: Any, annotation: Any, marker: Any) -> Any:
                resolved = super().claim(param, annotation, marker)
                if resolved is not None:
                    original = resolved.resolve

                    async def resolve(scope: Any, data: Any) -> Any:
                        threads.setdefault(f"resolve {param.name}", threading.get_ident())
                        return await original(scope, data)

                    resolved.resolve = resolve  # type: ignore[method-assign]
                return resolved

        def inline_filter(message: Message, inline: AnswerInt) -> bool:
            threads["inline filter"] = threading.get_ident()
            return inline == 42

        def thread_filter(message: Message, threaded: AnswerInt) -> bool:
            threads["thread filter"] = threading.get_ident()
            return threaded == 42

        dp = dispatcher(LoopResolver())

        @dp.message(inline_filter, blocking(thread_filter))
        def handler(message: Message, answer: AnswerInt) -> int:
            threads["handler"] = threading.get_ident()
            return answer

        assert await dp.feed_update(bot, update()) == 42
        assert threads.pop("inline filter") == loop_thread
        assert threads.pop("thread filter") != loop_thread
        assert threads.pop("handler") != loop_thread
        assert set(threads.values()) == {loop_thread}
        assert len(threads) == 3

    async def test_thread_mode_filter(self, bot: MockedBot):
        def is_answer(message: Message, answer: AnswerInt) -> bool:
            return answer == 42

        step = compile_filter(
            FilterObject(is_answer), SyncFilterMode.THREAD, binder=Binder((AnswerResolver(),))
        )
        assert await step.run(update().message, {}) is True

    async def test_failing_filter_skips_the_handler(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver(value=0))

        async def is_answer(message: Message, answer: AnswerInt) -> bool:
            return answer == 42

        @dp.message(is_answer)
        async def handler(message: Message) -> str:
            return "handled"

        assert await dp.feed_update(bot, update()) is UNHANDLED

    async def test_error_handler_gets_the_value(self, bot: MockedBot):
        resolver = AnswerResolver()
        dp = dispatcher(resolver)

        @dp.message()
        async def handler(message: Message) -> None:
            raise ValueError

        @dp.errors()
        async def on_error(event: ErrorEvent, answer: AnswerInt) -> int:
            return answer

        assert await dp.feed_update(bot, update()) == 42
        assert isinstance(resolver.scopes[0], ResolveScope)

    async def test_handler_result_hook_sees_the_resolved_result(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver())
        dp._on_handler_result = lambda value, data: value + 1

        @dp.message()
        async def handler(message: Message, answer: AnswerInt) -> int:
            return answer

        assert await dp.feed_update(bot, update()) == 43

    async def test_propagate_event_outside_feed_update_makes_a_scope(self):
        resolver = AnswerResolver()
        router = Router()

        @router.message()
        async def handler(message: Message, answer: AnswerInt) -> int:
            return answer

        dp = dispatcher(resolver)
        dp.include_router(router)
        assert await dp.propagate_event("message", update().message) == 42
        assert isinstance(resolver.scopes[0], ResolveScope)
        # A router outside a dispatcher has no resolvers: the by-name lookup
        assert await Router().propagate_event("message", update().message) is UNHANDLED


class TestConfiguration:
    async def test_error_raises_at_compile_not_registration(self, bot: MockedBot):
        dp = dispatcher(AnswerResolver(), AnswerResolver(marker=Other, name="others"))

        @dp.message()  # registering does not bind
        async def conflicted(
            message: Message, value: Annotated[int, Answer(), Other()]
        ) -> None: ...

        with pytest.raises(TypeError, match="conflicted"):
            await dp.feed_update(bot, update())
        with pytest.raises(TypeError, match="conflicted"):
            await dp.emit_startup()

    async def test_startup_without_resolvers_does_not_compile(self):
        dp = Dispatcher(disable_fsm=True)

        @dp.message()
        async def handler(message: Message, value: Annotated[int, Answer()], /) -> None: ...

        await dp.emit_startup()
        assert dp._snapshot is None

    async def test_appending_a_resolver_recompiles(
        self, bot: MockedBot, holders: list[SnapshotHolder]
    ):
        dp = Dispatcher(disable_fsm=True)

        @dp.message()
        async def handler(message: Message, answer: AnswerInt = 0) -> int:
            return answer

        holder = SnapshotHolder(dp)
        holders.append(holder)
        assert await dp.feed_update(bot, update()) == 0
        before = dp._snapshot

        with pytest.warns(RuntimeWarning, match="runner.refresh"):
            dp.param_resolvers.append(AnswerResolver())

        assert dp._snapshot is before
        assert await dp.feed_update(bot, update()) == 42
        assert dp._snapshot is not before
        # The running holder keeps its snapshot until refresh
        assert await execute(holder.current, bot, update(), {}) == 0
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            holder.refresh()
        assert await execute(holder.current, bot, update(), {}) == 42

"""The middleware ordering shared by the request and router managers (D39; moved from D-06)."""

import ast
import sys
from functools import wraps
from pathlib import Path

import pytest

from aiogram.utils import _middleware_order as order_module
from aiogram.utils._middleware_order import Entry, name, required_positional, resolve


class Recorder:
    def __init__(self, name: str | None = None) -> None:
        self.name = name or type(self).__name__

    async def __call__(self, ctx):
        return await ctx.next()


class Retry(Recorder):
    pass


class RateLimit(Recorder):
    pass


class Span(Recorder):
    pass


class Entries:
    def __init__(self) -> None:
        self.entries: list[Entry] = []

    def register(self, middleware, *, before=None, after=None) -> None:
        self.entries.append(Entry(middleware, middleware, before, after))

    def names(self) -> list[str]:
        return [entry.middleware.name for entry in resolve(self.entries)]


class TestOrder:
    def test_registration_order(self):
        entries = Entries()
        for item in "abc":
            entries.register(Recorder(item))
        assert entries.names() == ["a", "b", "c"]

    def test_before_places_outside(self):
        entries = Entries()
        entries.register(Retry("a"))
        entries.register(Recorder("b"), before=Retry)
        assert entries.names() == ["b", "a"]

    def test_after_by_instance(self):
        entries = Entries()
        first = Recorder("a")
        entries.register(Recorder("x"), after=first)  # anchor registered later
        entries.register(first)
        entries.register(Recorder("b"))
        assert entries.names() == ["a", "x", "b"]

    def test_class_anchor_first_match_and_subclass(self):
        class SubRetry(Retry):
            pass

        entries = Entries()
        entries.register(Recorder("a"))
        entries.register(SubRetry("r1"))
        entries.register(Retry("r2"))
        entries.register(Recorder("x"), before=Retry)
        assert entries.names() == ["a", "x", "r1", "r2"]

    def test_unrelated_entries_keep_their_order(self):
        # Kahn's algorithm with index tie-breaking would move "c" ahead of "b"
        entries = Entries()
        entries.register(Recorder("a"))
        entries.register(Recorder("b"))
        entries.register(Span("c"))
        entries.register(Recorder("d"), before=Span)
        assert entries.names() == ["a", "b", "d", "c"]

    @pytest.mark.parametrize("retry_first", [True, False])
    def test_retry_ratelimit_span(self, retry_first: bool):
        entries = Entries()
        if retry_first:
            entries.register(Retry())
            entries.register(Span())
            entries.register(RateLimit(), after=Retry, before=Span)
        else:
            entries.register(Span())
            entries.register(RateLimit(), before=Span)
            entries.register(Retry(), before=RateLimit)
        assert entries.names() == ["Retry", "RateLimit", "Span"]


class TestErrors:
    def test_missing_anchor(self):
        class Missing:
            pass

        entries = Entries()
        entries.register(Recorder(), after=Missing)
        with pytest.raises(
            ValueError,
            match=r"^request middleware Recorder is anchored after=.*Missing, which is not",
        ):
            entries.names()

    def test_missing_anchor_names_the_manager(self):
        entries = Entries()
        entries.register(Recorder(), before=Span)
        with pytest.raises(
            ValueError,
            match=r"^middleware Recorder on dp\.message outer is anchored before=Span",
        ):
            resolve(entries.entries, "middleware", " on dp.message outer")

    def test_self_anchor_is_missing(self):
        entries = Entries()
        middleware = Recorder()
        entries.register(middleware, before=middleware)
        with pytest.raises(ValueError, match="not registered"):
            entries.names()

    def test_cycle(self):
        entries = Entries()
        entries.register(Recorder("free"))
        entries.register(Retry(), after=RateLimit)
        entries.register(RateLimit(), after=Span)
        entries.register(Span(), after=Retry)
        entries.register(Recorder("downstream"), after=Span)
        with pytest.raises(ValueError, match="form a cycle: Span -> RateLimit -> Retry -> Span"):
            entries.names()


class TestSignature:
    def test_required_positional(self):
        async def one(ctx, extra=None, *, kw=None, **kwargs):
            pass

        async def three(handler, event, data):
            pass

        async def star(*args):
            pass

        @wraps(three)
        async def wrapped(*args, **kwargs):
            pass

        assert required_positional(one) == 1
        assert required_positional(three) == 3
        assert required_positional(Recorder()) == 1  # a bound __call__ has no self
        assert required_positional(wrapped) == 3  # follows functools.wraps
        assert required_positional(star) is None
        assert required_positional(object()) is None

    def test_name(self):
        assert name(Recorder) == "Recorder"
        assert name(Recorder()) == "Recorder"


def test_stdlib_only():
    """The session manager imports this module: it must not import the dispatcher (or aiogram)."""
    tree = ast.parse(Path(order_module.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    # annotationlib: imported on 3.14+ only, not in stdlib_module_names before that
    assert imported <= sys.stdlib_module_names | {"__future__", "annotationlib"}, imported


@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="annotations are evaluated at def before 3.14"
)
def test_required_positional_does_not_evaluate_annotations():
    namespace: dict[str, object] = {}
    # Deferred annotations (PEP 649): the name exists only for a type checker
    exec("async def middleware(ctx: OnlyForTypeCheckers) -> None: ...", namespace)  # noqa: S102
    assert required_positional(namespace["middleware"]) == 1


def test_object_anchor_is_identity():
    """Two equal middlewares stay distinct anchors; only a bound method matches by equality."""

    class Same(Recorder):
        def __eq__(self, other: object) -> bool:
            return isinstance(other, Same)

        __hash__ = None  # type: ignore[assignment]

    class Holder:
        async def method(self, ctx):
            return await ctx.next()

    first, second = Same("t1"), Same("t2")
    holder = Holder()
    entries = Entries()
    entries.register(first)
    entries.register(second)
    entries.register(Recorder("x"), before=second)
    assert entries.names() == ["t1", "x", "t2"]

    bound = Entries()
    bound.entries.append(Entry(holder.method, holder.method, None, None))
    bound.register(Recorder("y"), before=holder.method)
    assert [entry.middleware for entry in resolve(bound.entries)][1] == holder.method

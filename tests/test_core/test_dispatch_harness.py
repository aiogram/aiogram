"""B-12: the end-to-end dispatch harness (``benchmarks/b_gate/dispatch``).

Both sides run in this process on the A-06 tag's dispatcher (``aiogram_tag``, a renamed scratch
copy of the tag): 3.x pydantic updates and native views must land on the same handler for every
update of the mix. The tag comes from git (``v4-baseline/3.x-optimised``); CI's test jobs check
out the full history.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import json
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
if not (ROOT / "benchmarks" / "b_gate" / "gate.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

decode = pytest.importorskip("aiogram._core.decode")
views = pytest.importorskip("aiogram._core.views")
registry = pytest.importorskip("aiogram._core.registry")

from benchmarks.b_gate import dispatch as b12  # noqa: E402
from benchmarks.b_gate.dispatch import scratch  # noqa: E402

CORPUS = ROOT / "benchmarks" / "corpus"
TOPOLOGY = tomllib.loads((CORPUS / "routing" / "routing.52-handlers.toml").read_text("utf-8"))
UPDATES = {
    "update.text.small": json.loads((CORPUS / "wire" / "update.text.small.json").read_bytes())
}


def _mix() -> dict:
    """The topology with 100 events: every handler, command arguments, and unhandled texts."""
    events = list(TOPOLOGY["event"])
    handlers = [h for router in TOPOLOGY["router"] for h in router.get("handler", [])]
    for handler in handlers:
        (spec,) = handler["filters"]
        if spec["kind"] == "command":
            events += [_event(f"/{spec['commands'][0]}", handler["id"])]
            events += [_event(f"/{spec['commands'][0]} some args", handler["id"])]
        else:
            events += [_event(spec["value"], handler["id"])]
    events += [_event(text, "unhandled") for text in ("/c99", "t52", "T27", "c0", "/nope", "")]
    events += [_event(f"miss {i}", "unhandled") for i in range(100 - len(events))]
    assert len(events) == 100
    return {**TOPOLOGY, "event": events}


def _event(text: str, expect: str) -> dict:
    return {
        "name": text,
        "update": "update.text.small",
        "patch": {"message.text": text},
        "expect": expect,
    }


@pytest.fixture
def tag():
    tag = scratch.load()
    scratch.install_shims(tag, views)
    registry.register(views.Update, scratch.update_class(tag, views))
    yield tag
    registry.register(views.Update, views.Update)
    scratch.remove_shims(tag)


def _sides(tag):
    return {
        "3.x": lambda raw, bot: tag.types.Update.model_validate_json(raw, context={"bot": bot}),
        "native": decode.decode_update,
    }


@pytest.mark.parametrize("fsm", [True, False])
def test_both_sides_reach_the_same_handlers(tag, fsm):
    topology = _mix()
    outcomes = {}
    for side, decoder in _sides(tag).items():
        cell = b12.prepare(
            tag, topology, UPDATES, fsm=fsm, position=None, decode=decoder, routing_keys=False
        )
        outcomes[side] = asyncio.run(cell.outcomes())
        b12.check(outcomes[side], cell.expected)
    assert outcomes["3.x"] == outcomes["native"]
    assert len(outcomes["native"]) == 100


@pytest.mark.parametrize("position", ["first", "mid", "last", "unhandled"])
def test_a_position_cell_dispatches_fresh_updates(tag, position):
    cell = b12.prepare(
        tag,
        TOPOLOGY,
        UPDATES,
        fsm=True,
        position=position,
        decode=decode.decode_update,
        routing_keys=True,
    )

    async def run():
        batches = [cell.make() for _ in range(3)]
        assert len({id(batch[0]) for batch in batches}) == 3  # a new view per call
        for batch in batches:
            await cell.read(batch)
        return await cell.outcomes()

    got = asyncio.run(run())
    b12.check(got, cell.expected)
    assert isinstance(cell.make()[0], tag.types.Update)  # the ABC shim


def test_unknown_position_and_wrong_outcome_raise(tag):
    with pytest.raises(LookupError, match="sideways"):
        b12.prepare(
            tag, TOPOLOGY, UPDATES, fsm=False, position="sideways", decode=decode.decode_update
        )
    with pytest.raises(AssertionError, match="h1"):
        b12.check(["h0"], ["h1"])


def test_the_handler_reads_the_first_entity(tag):
    topology = copy.deepcopy(TOPOLOGY)
    updates = copy.deepcopy(UPDATES)
    updates["update.text.small"]["message"]["entities"] = [
        {"type": "bot_command", "offset": 0, "length": 3}
    ]
    for decoder in _sides(tag).values():
        cell = b12.prepare(tag, topology, updates, fsm=False, position="first", decode=decoder)
        assert asyncio.run(cell.outcomes()) == ["h0"]


@pytest.mark.parametrize(
    ("body", "event_type"),
    [
        (
            {"edited_message": {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}}},
            "edited_message",
        ),
        (
            {"channel_post": {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "channel"}}},
            "channel_post",
        ),
        (
            {
                "callback_query": {
                    "id": "1",
                    "from": {"id": 1, "is_bot": False, "first_name": "a"},
                    "chat_instance": "1",
                }
            },
            "callback_query",
        ),
        (json.loads((CORPUS / "wire" / "update.inline-query.json").read_bytes()), "inline_query"),
    ],
)
def test_update_event_type_follows_the_tag(tag, body, event_type):
    raw = json.dumps({"update_id": 1, **body}).encode()
    native = decode.decode_update(raw)
    assert native.event_type == tag.types.Update.model_validate_json(raw).event_type == event_type
    if event_type != "inline_query":  # an opaque spike field: only its type is known
        assert native.event is getattr(native, event_type)


def test_update_without_an_event_raises_the_tags_error(tag):
    native = decode.decode_update(b'{"update_id": 1}')
    with pytest.raises(tag.types.update.UpdateTypeLookupError):
        native.event_type


def test_shims_are_undone():
    tag = scratch.load()
    meta = type(tag.types.TelegramObject)
    before = {k: vars(meta).get(k) for k in ("__instancecheck__", "__subclasscheck__")}
    scratch.install_shims(tag, views)
    assert isinstance(decode.decode_update(b'{"update_id": 1}'), tag.types.Update)
    scratch.remove_shims(tag)
    assert {k: vars(meta).get(k) for k in before} == before
    assert not isinstance(decode.decode_update(b'{"update_id": 1}'), tag.types.Update)


def test_the_tags_type_checks_take_the_native_class_first():
    # D124: a native view passes `Command` and `UserContextMiddleware` without the ABC shim
    tag = scratch.load()
    command = importlib.import_module(f"{scratch.NAME}.filters.command")
    context = importlib.import_module(f"{scratch.NAME}.dispatcher.middlewares.user_context")
    original = command.Message, context.Update
    assert original == (tag.types.Message, tag.types.Update)
    meta = type(tag.types.TelegramObject)
    command.Message = (views.Message, original[0])  # already patched (attribution's variants)
    scratch.install_shims(tag, views)
    scratch.install_shims(tag, views)  # a second install does not nest
    registry.register(views.Update, scratch.update_class(tag, views))
    try:
        assert command.Message == (views.Message, original[0])
        assert context.Update == (views.Update, original[1])
        # `last` passes all 52 handlers, 26 of them `Command` filters
        cell = b12.prepare(
            tag, TOPOLOGY, UPDATES, fsm=True, position="last", decode=decode.decode_update
        )
        check, calls = vars(meta)["__instancecheck__"], []
        meta.__instancecheck__ = lambda cls, obj: calls.append(cls) or check(cls, obj)
        try:
            outcomes = asyncio.run(cell.outcomes())
        finally:
            meta.__instancecheck__ = check
        assert outcomes == ["h51"]
        assert calls == []  # a whole dispatch, and no check went through the shim
        update = cell.make()[0]
        assert isinstance(update.message, original[0])  # other checks still use the shim
    finally:
        registry.register(views.Update, views.Update)
        scratch.remove_shims(tag)
    assert (command.Message, context.Update) == original


def test_the_copy_lives_at_the_git_top_level(monkeypatch):
    # a ref's side imports aiogram from an exported tree inside the checkout (`.benchmarks/trees`)
    exported = ROOT / "benchmarks" / "b_gate" / "dispatch" / "__init__.py"  # a subdirectory
    spec = type("Spec", (), {"origin": str(exported)})
    real = scratch.importlib.util.find_spec
    monkeypatch.setattr(
        scratch.importlib.util,
        "find_spec",
        lambda name, *args: spec if name == "aiogram" else real(name, *args),
    )
    sha = scratch.load_gate()["baseline"]["commit"]
    root = scratch.build(sha)
    assert root == ROOT.resolve() / ".benchmarks" / "scratch" / f"{sha}-r{scratch.REWRITE}"
    assert (root / "aiogram_tag" / "dispatcher" / "dispatcher.py").exists()


def test_the_copy_is_renamed():
    rewritten = scratch._rewrite(
        "from aiogram.types import X\nimport aiogram\n    from aiogram import F\n"
        'name = "aiogram.types."\naiogram_x = 1\nfrom aiogramx import y\n'
        "import aiogram, sys\nfrom magic_filter import MagicFilter\nimport aiogram"
    )
    assert rewritten == (
        "from aiogram_tag.types import X\nimport aiogram_tag\n    from aiogram_tag import F\n"
        'name = "aiogram_tag.types."\naiogram_x = 1\nfrom aiogramx import y\n'
        "import aiogram_tag, sys\nfrom magic_filter_tag import MagicFilter\nimport aiogram_tag"
    )
    tag = scratch.load()
    assert tag.__name__ == "aiogram_tag"
    assert tag.Dispatcher.__module__.startswith("aiogram_tag.")
    assert scratch.load() is tag


def test_the_copy_resolves_filters_with_the_tags_magic_filter():
    tag = scratch.load()
    filters = importlib.import_module(scratch.FILTERS)
    assert isinstance(tag.F, filters.MagicFilter)
    sha = scratch.load_gate()["baseline"]["commit"]
    tag_lock = tomllib.loads(
        subprocess.run(
            ["git", "show", f"{sha}:uv.lock"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )
    (pinned,) = [p["version"] for p in tag_lock["package"] if p["name"] == "magic-filter"]
    assert filters.__version__ == pinned != importlib.import_module("magic_filter").__version__


@pytest.mark.parametrize(
    "router",
    [
        {"name": "dp", "outer_middlewares": [{"event": "message", "kind": "drop"}]},
        {
            "name": "dp",
            "handler": [{"id": "h", "event": "message", "filters": [{"kind": "sync"}]}],
        },
    ],
)
def test_unknown_kinds_are_refused(tag, router):
    with pytest.raises(ValueError, match="unknown"):
        b12.build_dispatcher(tag, {"router": [router]}, fsm=False)


@pytest.mark.skipif(registry is None, reason="no registry")
def test_a_failed_native_cell_undoes_the_shims():
    from benchmarks.adapters import aiogram4

    with pytest.raises(LookupError):
        aiogram4.GATE["dispatch"](
            TOPOLOGY, UPDATES, fsm=False, position="sideways", routing_keys=False
        )
    assert type(decode.decode_update(b'{"update_id": 1}')) is views.Update
    assert not isinstance(decode.decode_update(b'{"update_id": 1}'), scratch.load().types.Update)


@pytest.mark.skipif(registry is None, reason="no registry")
def test_a_failed_native_cell_setup_undoes_the_shims(monkeypatch):
    from benchmarks.adapters import aiogram4

    def broken(tag, views):
        raise RuntimeError("no update class")

    monkeypatch.setattr(scratch, "update_class", broken)
    with pytest.raises(RuntimeError, match="no update class"):
        aiogram4.GATE["dispatch"](TOPOLOGY, UPDATES, fsm=False, position=None, routing_keys=False)
    assert not isinstance(decode.decode_update(b'{"update_id": 1}'), scratch.load().types.Update)

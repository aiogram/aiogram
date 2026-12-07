"""B-12: the end-to-end dispatch harness (``benchmarks/b_gate/dispatch``).

Both sides run in this process on the A-06 tag's dispatcher (``aiogram_tag``, a renamed scratch
copy of the tag): 3.x pydantic updates and native views must land on the same handler for every
update of the mix. The tag comes from git (``v4-baseline/3.x-optimised``); CI's test jobs check
out the full history.
"""

from __future__ import annotations

import asyncio
import copy
import json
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


def test_the_copy_is_renamed():
    rewritten = scratch._rewrite(
        "from aiogram.types import X\nimport aiogram\n    from aiogram import F\n"
        'name = "aiogram.types."\naiogram_x = 1\nfrom aiogramx import y\n'
    )
    assert rewritten == (
        "from aiogram_tag.types import X\nimport aiogram_tag\n    from aiogram_tag import F\n"
        'name = "aiogram_tag.types."\naiogram_x = 1\nfrom aiogramx import y\n'
    )
    tag = scratch.load()
    assert tag.__name__ == "aiogram_tag"
    assert tag.Dispatcher.__module__.startswith("aiogram_tag.")
    assert scratch.load() is tag

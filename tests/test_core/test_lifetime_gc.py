"""B-11: reference cycles through views are collectable (R03).

Each view reports its bot and every cached child once in ``tp_traverse`` (``views/cache.rs``), so a
cycle that runs through a bot, a session or user state is found by the collector. The allocation
check reads ``_core._alloc_stats()``, present only in an ``alloc-stats`` build (``make bench``).
"""

from __future__ import annotations

import gc
import weakref
from pathlib import Path

import pytest

from aiogram import _core

views, registry = _core.views, _core.registry
decode_update = _core.decode.decode_update

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)
REALISTIC = (CORPUS / "update.realistic.json").read_bytes()


class Bot:
    """A bot-like object: the updates it handles are bound to it."""


class Session:
    """A session-like object that keeps a cached child of a view."""


class State:
    """User state."""


class Message(views.Message):
    """A registered subclass: its instances take attributes."""


@pytest.fixture
def registered():
    registry.register(views.Message, Message)
    yield
    registry.register(views.Message, views.Message)


def live_bytes() -> int | None:
    stats = getattr(_core, "_alloc_stats", None)
    return None if stats is None else stats()[0]


def build_cycles() -> list[weakref.ref]:
    """Every cycle shape R03 names, returning weakrefs to the Python participants."""
    bot, other = Bot(), Bot()
    session, state = Session(), State()

    # bot -> bound update -> bot
    bot.update = decode_update(REALISTIC, bot)
    message = bot.update.message
    assert type(message) is Message

    # a user subclass instance that stores the message in its own attribute, and user state
    # that holds the message which holds the state
    message.me = message
    message.state = state
    state.message = message

    # bot -> session -> cached child (shared with the message's cache) -> bot
    bot.session = session
    session.bot = bot
    session.chat = message.chat
    session.entities = message.caption_entities

    # a second bot holding a remounted view of the same payload, which holds that bot
    other.message = message.as_(other)
    other.message.owner = other
    session.other = other

    return [weakref.ref(x) for x in (bot, other, session, state, message, other.message)]


def test_cycles_through_bot_and_session_are_collectable(registered):
    """R03: after the last outside reference goes, one collection frees every participant and the
    native allocations of the views."""
    gc.collect()
    build_cycles()  # warm process-wide state
    gc.collect()
    baseline = live_bytes()

    gc.disable()  # no automatic collection between the build and the liveness check
    try:
        refs = build_cycles()
        assert all(ref() is not None for ref in refs)  # only the cycles keep them alive
    finally:
        gc.enable()
    gc.collect()
    assert [ref() for ref in refs] == [None] * len(refs)
    if baseline is not None:
        assert live_bytes() == baseline


def test_a_cycle_through_a_cached_child_is_collectable(registered):
    """A child view's cache holding user state that points back at the parent."""
    update = decode_update(REALISTIC)
    chat = update.message.chat
    state = State()
    state.update = update
    update.message.state = state
    state.chat = chat
    ref = weakref.ref(state)
    del update, chat, state
    gc.collect()
    assert ref() is None

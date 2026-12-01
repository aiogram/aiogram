"""B-07: bound views (D103, R02). `obj.as_(bot)` is a new view over the same data; a view's
children carry its bot; nothing redirects another holder's bot.

Until B-09's shortcuts land, `.bot` stands for what a shortcut captures: both read the view's
own bot slot.
"""

import copy
import gc
import pickle
import threading
import weakref

import pytest

from aiogram import _core
from tests.test_core.test_values import CLASSES, REALISTIC, minimal

views = _core.views
decode_update = _core.decode.decode_update


class Bot:
    """Any object can be a view's bot."""


def test_as_returns_an_independent_view():
    b1, b2 = Bot(), Bot()
    m = decode_update(REALISTIC, b1).message
    m2 = m.as_(b2)
    assert m.bot is b1
    assert m2.bot is b2
    assert m2.chat.bot is b2
    assert m.chat.bot is b1
    assert m2 == m
    assert hash(m2) == hash(m)
    assert type(m2) is type(m)
    assert m2.raw_json == m.raw_json
    # a view of its own: identity holds within it, not across `as_` (D103)
    assert m2.chat is m2.chat
    assert m2.chat is not m.chat


def test_remount_before_and_after_child_materialisation():
    """R02: `update.as_(b2)` changes nothing that was read before it, nor what is read after it
    from the original."""
    b1, b2 = Bot(), Bot()
    update = decode_update(REALISTIC, b1)
    before = update.message
    before_chat = before.chat
    captured = before.bot  # what a shortcut called now would use

    remounted = update.as_(b2)

    assert update.bot is b1
    assert update.message is before
    assert update.message.bot is b1
    assert before_chat.bot is b1
    assert captured is b1
    # read after the call, from both views
    assert update.message.from_user.bot is b1
    assert update.message.entities is None or all(e.bot is b1 for e in update.message.entities)
    assert remounted.bot is b2
    assert remounted.message.bot is b2
    assert remounted.message.chat.bot is b2
    assert remounted.message.from_user.bot is b2
    assert all(p.bot is b2 for p in remounted.message.photo)
    assert remounted.message is not before
    assert remounted == update


def test_children_inherit_the_bot_of_their_view():
    bot = Bot()
    update = decode_update(REALISTIC, bot)
    message = update.message
    assert message.bot is bot
    assert message.reply_to_message.chat.bot is bot
    assert all(e.bot is bot for e in message.caption_entities)
    assert decode_update(REALISTIC).message.chat.bot is None


def test_as_with_the_same_bot_is_the_object_itself():
    bot = Bot()
    update = decode_update(REALISTIC, bot)
    assert update.as_(bot) is update
    unbound = decode_update(REALISTIC)
    assert unbound.as_(None) is unbound
    assert unbound.as_(bot=None) is unbound


def test_as_none_unbinds():
    bot = Bot()
    message = decode_update(REALISTIC, bot).message
    unbound = message.as_(None)
    assert unbound.bot is None
    assert unbound.chat.bot is None
    assert message.bot is bot
    assert unbound == message
    bound = unbound.as_(bot)
    assert bound.bot is bot
    assert bound is not message


def test_remounted_update_rebuilds_routing_keys():
    update = decode_update(REALISTIC, Bot())
    keys = update.routing_keys()
    remounted = update.as_(Bot())
    assert remounted.routing_keys() is not keys
    assert remounted.routing_keys() is remounted.routing_keys()
    assert remounted.routing_keys().event_type == keys.event_type


def test_a_failed_update_rebinds():
    raw = b'{"update_id": 42, "message": {"message_id": "x", "date": 1, "chat": {}}}'
    b1, b2 = Bot(), Bot()
    failed = decode_update(raw, b1)
    other = failed.as_(b2)
    assert type(other) is views.Update
    assert other.bot is b2
    assert failed.bot is b1
    assert other.update_id == 42
    assert other.decode_error.path == failed.decode_error.path
    assert other.raw_json == raw
    assert other == failed


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_every_class_rebinds(cls):
    b1, b2 = Bot(), Bot()
    obj = cls.from_dict(minimal(cls), bot=b1)
    other = obj.as_(b2)
    assert type(other) is cls
    assert other.bot is b2
    assert obj.bot is b1
    assert other == obj
    assert other.raw_json == obj.raw_json
    assert other.to_json() == obj.to_json()
    assert copy.copy(other).bot is b2
    assert pickle.loads(pickle.dumps(other)).bot is None
    assert cls.from_dict(minimal(cls)).bot is None


def test_constructor_seeding_with_a_bound_child():
    """D53 / B-06: a constructor is unbound, so a bound child is not seeded; a bound build with
    children bound to the same bot is (the toolkit's already-bound updates, H-13)."""
    bot = Bot()
    m = views.Message.from_dict(minimal(views.Message), bot=bot)
    update = views.Update(update_id=1, message=m)
    assert update.message is not m
    assert update.message == m
    assert update.message.bot is None
    assert update.bot is None

    bound = views.Update.from_dict({"update_id": 1, "message": m}, bot=bot)
    assert bound.message is m
    assert bound.message.chat.bot is bot
    # another bot's child is not seeded: it would carry the wrong bot
    other = views.Update.from_dict({"update_id": 1, "message": m}, bot=Bot())
    assert other.message is not m
    assert other.message.bot is other.bot


def test_cycles_through_a_rebound_view_are_collected():
    for _ in range(3):
        bot = Bot()
        bot.update = decode_update(REALISTIC).as_(bot)
        bot.chat = bot.update.message.chat
        assert gc.is_tracked(bot.update)
        alive = weakref.ref(bot)
        del bot
        gc.collect()
        assert alive() is None


def test_two_bots_cannot_redirect_each_others_shortcuts():
    """R02 gate (cp311, cp314t): two threads bind one decoded payload to their own bot and read
    `.message.chat.bot` 10k times each; every read returns its own view's bot."""
    source_bot = Bot()
    source = decode_update(REALISTIC, source_bot)
    bots = Bot(), Bot()
    rounds = 10_000
    barrier = threading.Barrier(len(bots), timeout=30)
    wrong: list[tuple[object, object]] = []
    errors: list[BaseException] = []
    done: list[int] = []

    def run(bot: Bot) -> None:
        try:
            mine = source.as_(bot)
            barrier.wait()
            for _ in range(rounds):
                reads = (mine.message.chat.bot, source.as_(bot).message.chat.bot)
                wrong.extend((bot, got) for got in reads if got is not bot)
                if source.message.chat.bot is not source_bot:
                    wrong.append((source_bot, source.message.chat.bot))
            done.append(rounds)
        except BaseException as e:  # re-raised below: a dead thread must fail the test
            barrier.abort()
            errors.append(e)

    threads = [threading.Thread(target=run, args=(bot,)) for bot in bots]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not any(thread.is_alive() for thread in threads)
    if errors:
        raise errors[0]
    assert done == [rounds] * len(bots)
    assert wrong == []
    assert source.bot is source_bot

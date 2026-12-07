"""B-11: interpreter teardown with live views (R03).

A child interpreter leaves bound views, reference cycles through them, registered subclasses and a
thread's views alive when it exits; finalisation must free them without a crash on the lowest
supported CPython and on free-threaded builds (``PYTHON_GIL=0`` is inherited from the parent).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

TEARDOWN = r"""
import sys, threading
from aiogram import _core

views, registry = _core.views, _core.registry
RAW = open(sys.argv[1], "rb").read()


class Message(views.Message):
    def __del__(self):
        # runs during finalisation: reads its own cache and its bot
        self.chat, self.caption_entities, self.bot


class Entity(views.MessageEntity):
    pass


registry.register(views.Message, Message)
registry.register(views.MessageEntity, Entity)


class Bot:
    pass


bot, other = Bot(), Bot()
bot.update = _core.decode.decode_update(RAW, bot)  # a cycle through a bound view
message = bot.update.message
message.me = message  # a cycle through a registered subclass
other.message = message.as_(other)  # a remounted view in a cycle with another bot
chat, entities = message.chat, message.caption_entities  # cached children held by globals
response = _core.decode.decode_updates_response(open(sys.argv[2], "rb").read(), bot)

held = []
ready = threading.Event()


def worker():
    held.append(_core.decode.decode_update(RAW, bot).message.chat)
    ready.set()
    threading.Event().wait()  # parked forever: a daemon thread alive at exit


threading.Thread(target=worker, daemon=True).start()
assert ready.wait(10)
print("exiting")
"""


def test_interpreter_teardown_with_live_views():
    """R03: the child exits 0 with no fatal error while every kind of view is still alive."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            TEARDOWN,
            str(CORPUS / "update.realistic.json"),
            str(CORPUS / "response.getUpdates.100.spike.json"),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "exiting\n"
    assert "Fatal Python error" not in result.stderr
    assert "Exception ignored" not in result.stderr, result.stderr

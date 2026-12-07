"""B-11: the per-view cache under contention and re-entry (R03, 07 §2 / §5).

The cache publishes each child by compare-and-set, never under a lock (``views/cache.rs``): a racing
loser drops its own object and returns the winner's, so a rare double build is allowed, a second
object handed out is not. Free-threaded runs (cp314t, ``PYTHON_GIL=0``) are where the races are
real; the conftest guard fails the session if the GIL comes back.

The allocation checks read ``_core._alloc_stats()``, which only an ``alloc-stats`` build has
(``make bench``); release wheels (CI) run every other assertion of these tests.
"""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from aiogram import _core

decode_update = _core.decode.decode_update

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)
REALISTIC = (CORPUS / "update.realistic.json").read_bytes()

THREADS = 32
TIMEOUT = 60  # seconds per join: a hang fails the test instead of the CI job


class Bot:
    """Any object can be a view's bot."""


def live_bytes() -> int | None:
    """Live native bytes, or ``None`` when this build does not count them."""
    stats = getattr(_core, "_alloc_stats", None)
    return None if stats is None else stats()[0]


def run_threads(target, n: int = THREADS) -> None:
    """Runs ``target(barrier)`` on ``n`` threads released together; re-raises the first error."""
    barrier = threading.Barrier(n, timeout=TIMEOUT)
    errors: list[BaseException] = []

    def work() -> None:
        try:
            target(barrier)
        except BaseException as e:  # noqa: BLE001  reported by the main thread
            errors.append(e)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(n)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=TIMEOUT)
    assert not any(t.is_alive() for t in threads), "a thread did not finish"
    if errors:
        raise errors[0]


def first_access(update) -> list[tuple[object, ...]]:
    """What each of ``THREADS`` threads got from one simultaneous first access."""
    seen: list[tuple[object, ...]] = []

    def read(barrier: threading.Barrier) -> None:
        barrier.wait()
        message = update.message
        seen.append((message, message.chat, message.caption_entities, message.photo))

    run_threads(read)
    return seen


def test_concurrent_first_access_returns_one_wrapper():
    """R03: N threads reading one fresh view's children all get the identical objects, and the
    losers' builds are freed: after the race the view holds exactly what one reader leaves."""
    gc.collect()
    first_access(decode_update(REALISTIC))  # warm process-wide state (interned names, types)
    gc.collect()
    baseline = live_bytes()

    single = decode_update(REALISTIC, Bot())
    message = single.message
    _ = message.chat, message.caption_entities, message.photo
    gc.collect()
    one_reader = live_bytes()
    del single, message

    for _ in range(20):
        update = decode_update(REALISTIC, Bot())
        seen = first_access(update)
        assert len(seen) == THREADS
        assert all(a is b for row in seen for a, b in zip(row, seen[0], strict=True))
        message = update.message
        again = (message, message.chat, message.caption_entities, message.photo)
        assert all(a is b for a, b in zip(again, seen[0], strict=True))
        del seen, message, again
        gc.collect()
        if one_reader is not None:
            assert live_bytes() == one_reader, "a losing build was not freed"
        del update

    gc.collect()
    if baseline is not None:
        assert live_bytes() == baseline


# -- re-entry --------------------------------------------------------------------------------------

# Run in a child process, so a native self-deadlock (which holds the GIL on a GIL build) fails the
# test: after its imports the child arms `faulthandler.dump_traceback_later(10, exit=True)`, a C
# watchdog thread that needs no GIL, so the re-entry part has 10 s; `subprocess.run(timeout=60)` is
# the backstop that also covers interpreter start and `import aiogram` (slow at the dependency
# floors).
#
# Python runs inside a cache build in two ways, and each re-enters the same parent's cache:
# - on cp311, the cycle collector runs when an allocation crosses the threshold, so with threshold 1
#   a `gc.callbacks` hook fires while the six registered `MessageEntity` objects of one tuple are
#   being allocated, before the tuple is published;
# - a racing loser's objects are dropped inside `publish`, which runs their `__del__`; free-threaded
#   builds have real losers. From 3.12 on the collector only runs at the eval breaker, so on a GIL
#   build >= 3.12 neither path is reachable and only the render hook re-enters.
# The render hook (B-09) decodes, reads the cache and encodes from inside `encode`.
REENTRY = r"""
import faulthandler, gc, json, sys, sysconfig, threading, time
from aiogram import _core

faulthandler.dump_traceback_later(10, exit=True)  # a deadlock below exits 1 with every stack
gc.freeze()  # the imported heap out of the threshold-1 collections below

views, registry = _core.views, _core.registry
RAW = open(sys.argv[1], "rb").read()
FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
state = {"update": None, "building": False}
hits = {"gc": 0, "del": 0, "render": 0}
lock = threading.Lock()  # counts only, never held while calling `_core`
errors = []  # a hook's exception goes to the unraisable hook, so the checks record instead


class Entity(views.MessageEntity):
    @property
    def siblings(self):
        # the same parent's cache, read again while one of its builds is in flight
        return state["update"].message.caption_entities

    def __del__(self):
        update = state["update"]
        if update is not None:
            with lock:
                hits["del"] += 1
            first, again = self.siblings, update.message.caption_entities
            if first is not again or len(first) != 6:
                errors.append("__del__: a second tuple")


registry.register(views.MessageEntity, Entity)


def on_gc(phase, info):
    if phase == "start" and state["building"]:
        hits["gc"] += 1
        try:
            if len(Entity.siblings.fget(None)) != 6:
                errors.append("gc: wrong tuple")
        except BaseException as e:
            errors.append(f"gc: {e!r}")

gc.callbacks.append(on_gc)
for _ in range(20):
    state["update"] = update = _core.decode.decode_update(RAW)
    message = update.message
    gc.set_threshold(1)
    state["building"] = True
    entities = message.caption_entities
    state["building"] = False
    gc.set_threshold(700)
    assert entities is message.caption_entities and len(entities) == 6
gc.callbacks.remove(on_gc)
state["update"] = None
del update, message, entities
hits["del"] = 0  # only losers count from here: nothing else of a held view dies in the loop

deadline = time.monotonic() + 4  # stops at the first loser, or fails the `hits` check below
for _ in range(2000 if FREE_THREADED else 20):
    state["update"] = update = _core.decode.decode_update(RAW)
    barrier = threading.Barrier(16)
    seen = []

    def read():
        barrier.wait()
        seen.append(update.message.caption_entities)

    threads = [threading.Thread(target=read) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(s is seen[0] for s in seen)
    del read, threads, barrier, seen
    state["update"] = None
    del update
    if hits["del"] or time.monotonic() > deadline:
        break


class Lazy:
    def __aiogram_render__(self, ctx):
        with lock:
            hits["render"] += 1
        update = _core.decode.decode_update(RAW)
        chat = update.message.chat
        assert chat is update.message.chat
        inner = _core.methods.SendMessage(chat_id=chat.id, text="inner")
        assert json.loads(_core.encoder.encode(inner).data)["text"] == "inner"
        return "outer", None


method = _core.methods.SendMessage(chat_id=1, text=Lazy())

def encode(n):
    for _ in range(n):
        assert json.loads(_core.encoder.encode(method).data)["text"] == "outer"

threads = [threading.Thread(target=encode, args=(10,)) for _ in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
assert hits["render"] == 80, hits

if sys.version_info < (3, 12):
    assert hits["gc"] >= 20, hits  # at least once per build
if FREE_THREADED:
    assert hits["del"] >= 1, hits  # a loser's `__del__` re-entered at least once
assert errors == [], errors
faulthandler.cancel_dump_traceback_later()  # shutdown is the teardown test's job
print("done", json.dumps(hits))
"""


def test_reentrant_materialisation_does_not_deadlock():
    """R03: Python code that runs inside a cache build (a collector callback, a loser's
    ``__del__``, a render hook) and reads the same parent's cache finishes; a deadlock fails the
    test 10 s after the child's imports (60 s if the start itself hangs)."""
    try:
        result = subprocess.run(
            [sys.executable, "-c", REENTRY, str(CORPUS / "update.realistic.json")],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("deadlock: the re-entry script did not finish in 60 s", pytrace=False)
    if "Timeout (0:00:10)!" in result.stderr:
        pytest.fail(f"deadlock: the re-entry part did not finish in 10 s\n{result.stderr}")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("done"), result.stdout
    # an exception in a hook or a thread is only printed ("Exception ignored", a thread traceback)
    assert result.stderr == "", result.stderr


# -- 07 §5 races -----------------------------------------------------------------------------------


def test_concurrent_decode_of_the_same_bytes():
    """07 §5: N threads decode one shared bytes object; each gets its own equal view."""
    expected = decode_update(REALISTIC).to_dict()
    views: list[object] = []

    def decode(barrier: threading.Barrier) -> None:
        barrier.wait()
        update = decode_update(REALISTIC)
        assert update.message.chat.id == expected["message"]["chat"]["id"]
        assert update.to_dict() == expected
        views.append(update)

    run_threads(decode)
    assert len({id(v) for v in views}) == THREADS


def test_contended_as_views_do_not_redirect():
    """07 §5, D103: ``as_()`` views of one payload for different bots, taken and read under
    contention; every view and every child of it keeps its own bot."""
    for _ in range(10):
        message = decode_update(REALISTIC, Bot()).message
        original = message.bot

        def remount(barrier: threading.Barrier, message=message, original=original) -> None:
            bot = Bot()
            barrier.wait()
            mine = message.as_(bot)
            for _ in range(3):
                assert mine.bot is bot
                assert mine.chat.bot is bot
                assert all(e.bot is bot for e in mine.caption_entities)
                assert message.chat.bot is original

        run_threads(remount)
        assert message.bot is original


def test_concurrent_raw_and_to_dict():
    """07 §5: ``.raw``, ``.raw_json`` and ``to_dict()`` on one object from N threads: each call
    returns an equal, fresh container."""
    message = decode_update(REALISTIC).message
    raw, raw_json, as_dict = message.raw, message.raw_json, message.to_dict()
    got: list[tuple[object, ...]] = []

    def read(barrier: threading.Barrier) -> None:
        barrier.wait()
        for _ in range(10):
            got.append((message.raw, message.raw_json, message.to_dict()))

    run_threads(read)
    assert all(r == raw and j == raw_json and d == as_dict for r, j, d in got)
    assert len({id(r) for r, _, _ in got}) == len(got)  # never one shared mutable dict

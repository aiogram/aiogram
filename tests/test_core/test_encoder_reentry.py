"""B-09 acceptance: the lazy-text render call-out holds no Rust lock (06 §3, D117).

The render hook re-enters ``_core``: it decodes an update, builds a method (with an unknown
keyword, so the D99 "warned" lock is taken too) and encodes it, including a lazy text of its own.
It must not deadlock and must run exactly once per ``encode``. The threaded case runs the same
re-entry from 8 threads at once (free-threaded on cp314t with ``PYTHON_GIL=0``); every thread is
joined with a timeout, since the suite has no per-test timeout.
"""

from __future__ import annotations

import json
import threading
import uuid
import warnings
from pathlib import Path

import pytest

from aiogram.warnings import AiogramUnknownParameterWarning

encoder = pytest.importorskip("aiogram._core.encoder")
methods = pytest.importorskip("aiogram._core.methods")
decode = pytest.importorskip("aiogram._core.decode")

UPDATE = (Path(__file__).parents[2] / "benchmarks/corpus/wire/update.text.small.json").read_bytes()


class Plain:
    """A lazy text that renders without re-entry."""

    def __aiogram_render__(self, ctx: object) -> tuple[str, None]:
        return "inner", None


class Reentrant:
    """A lazy text whose render decodes an update and encodes another method."""

    def __init__(self) -> None:
        self.calls = 0
        self.lock = threading.Lock()  # counts across threads, never held while calling `_core`
        self.key = f"extra_{uuid.uuid4().hex}"

    def __aiogram_render__(self, ctx: object) -> tuple[str, list[dict[str, object]]]:
        assert ctx is None
        with self.lock:
            self.calls += 1
        update = decode.decode_update(UPDATE)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", AiogramUnknownParameterWarning)
            inner = methods.SendMessage(
                chat_id=update.message.chat.id, text=Plain(), **{self.key: 1}
            )
        body = json.loads(encoder.encode(inner).data)
        assert body["text"] == "inner"
        return "outer", [{"type": "bold", "offset": 0, "length": 5}]


def test_render_reenters_core_once_per_encode():
    lazy = Reentrant()
    method = methods.SendMessage(chat_id=1, text=lazy)
    for expected in (1, 2):
        body = json.loads(encoder.encode(method).data)
        assert body["text"] == "outer"
        assert body["entities"] == [{"type": "bold", "offset": 0, "length": 5}]
        assert lazy.calls == expected


def test_render_reenters_core_from_threads():
    lazy = Reentrant()
    method = methods.SendMessage(chat_id=1, text=lazy)
    threads_n, rounds = 8, 25
    start = threading.Barrier(threads_n)
    errors: list[BaseException] = []

    def work() -> None:
        try:
            start.wait()
            for _ in range(rounds):
                assert json.loads(encoder.encode(method).data)["text"] == "outer"
        except BaseException as e:  # noqa: BLE001  reported by the main thread
            errors.append(e)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(threads_n)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "deadlock: a thread did not finish"
    assert errors == []
    assert lazy.calls == threads_n * rounds

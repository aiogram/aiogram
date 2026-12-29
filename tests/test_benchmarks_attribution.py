from collections import Counter
from pathlib import Path

import pytest

if not (Path(__file__).parent.parent / "benchmarks" / "b_gate" / "gate.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

from benchmarks.b_gate import attribution  # noqa: E402


def test_handlers_passed_per_position_and_the_fit():
    def handlers(*ids):
        return [{"id": i, "event": "message"} for i in ids]

    # listed out of walk order: dp, then b (child of a) before a; the dispatcher walks dp, a, b
    topology = {
        "router": [
            {"name": "dp", "handler": handlers("d")},
            {"name": "b", "parent": "a", "handler": handlers("b1")},
            {"name": "a", "parent": "dp", "handler": handlers("a1", "a2")},
        ],
        "event": [
            {"name": "first", "expect": "d"},
            {"name": "mid", "expect": "a2"},
            {"name": "last", "expect": "b1"},
            {"name": "unhandled", "expect": "unhandled"},
        ],
    }
    positions = ("first", "mid", "last", "unhandled")
    assert [attribution.passed(topology, p) for p in positions] == [1, 3, 4, 4]
    topology["router"][0]["handler"].append({"id": "q", "event": "callback_query"})
    with pytest.raises(ValueError, match="message-handler"):
        attribution.passed(topology, "first")
    assert attribution.fit([(1, 3.0), (2, 5.0), (3, 7.0)]) == {
        "intercept_us": 1.0,
        "slope_ns": 2000.0,
    }


class Holder:
    __slots__ = ("chat", "entities", "text")

    @property
    def kind(self):
        return "x"

    def method(self):
        return None


class Reads:
    """Counts reads like the attribution counters do."""

    def __init__(self, counts, name, **values):
        object.__setattr__(self, "_counts", counts)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_values", values)

    def __getattr__(self, attr):
        self._counts[f"{self._name}.{attr}"] += 1
        return self._values[attr]


def test_replay_reads_only_data_attributes_holders_first():
    counts = Counter(
        {
            "Message.text": 3,
            "Message.kind": 2,  # a property
            "Message.method": 1,  # a method
            "Message.__class__": 26,  # the ABC shim's reads
            "Update._bot": 1,  # a private attribute (3.x `bot` reads it)
            "Message.chat": 1,
            "Chat.id": 2,
            "Update.message": 2,
            "Other.x": 1,  # not a replayed class
        }
    )
    classes = {"Update": Holder, "Message": Holder, "Chat": Holder}
    plan = attribution.replay_plan(counts, classes)
    assert plan == [
        ("Update", "message", 2),
        ("Message", "chat", 1),
        ("Message", "text", 3),
        ("Chat", "id", 2),
    ]
    seen = Counter()
    chat = Reads(seen, "Chat", id=7)
    message = Reads(seen, "Message", chat=chat, text="t")
    attribution.replay(Reads(seen, "Update", message=message), plan)
    assert seen == Counter(
        {"Update.message": 2, "Message.chat": 1, "Message.text": 3, "Chat.id": 2}
    )

from collections import Counter

from benchmarks.b_gate import attribution


def test_handlers_passed_per_position_and_the_fit():
    topology = {
        "router": [{"handler": [{"id": "a"}, {"id": "b"}]}, {"handler": [{"id": "c"}]}],
        "event": [
            {"name": "first", "expect": "a"},
            {"name": "last", "expect": "c"},
            {"name": "unhandled", "expect": "unhandled"},
        ],
    }
    assert [attribution.passed(topology, p) for p in ("first", "last", "unhandled")] == [1, 3, 3]
    assert attribution.fit({1: 3.0, 2: 5.0, 3: 7.0}) == {"intercept_us": 1.0, "slope_ns": 2000.0}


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

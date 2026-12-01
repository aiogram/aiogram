"""B-08: subclassing the spike views and `aiogram._core.registry` (01 §3.5, D83, D84)."""

import abc
import copy
import gc
import json
import pickle
import threading
import warnings
import weakref
from pathlib import Path

import pytest

from aiogram import _core

views = _core.views
registry = _core.registry
decode_update = _core.decode.decode_update

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "wire"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

REALISTIC = (CORPUS / "update.realistic.json").read_bytes().strip()
CHAT = {"id": 1, "type": "private"}
ABSTRACT = {"TelegramObject", "MaybeInaccessibleMessage", "MessageOrigin"}
CONCRETE = [
    getattr(views, name)
    for name in sorted(views.__all__)
    if name not in {*ABSTRACT, "RoutingKeys", "_load"}
]


@pytest.fixture(autouse=True)
def _restore_registry():
    """The registry is process-wide: every test leaves it empty."""
    yield
    for cls in CONCRETE:
        registry.register(cls, cls)


class Bot:
    """Any object can be a view's bot."""


class MyMessage(views.Message):
    def __new__(cls, *args, **kwargs):
        raise AssertionError("__new__ must not run for decoded objects")

    def __init__(self, *args, **kwargs):
        raise AssertionError("__init__ must not run for decoded objects")

    @property
    def shout(self) -> str:
        return (self.text or self.caption or "").upper()

    def describe(self) -> str:
        return f"#{self.message_id}"


class PlainMessage(views.Message):
    """A subclass with no `__new__` / `__init__` of its own."""


def update_with(**event) -> bytes:
    return json.dumps({"update_id": 1, **event}).encode()


def message_json(**fields) -> dict:
    return {"message_id": 1, "date": 1700000000, "chat": CHAT, **fields}


# -- the decoder creates the registered class -------------------------------------------------


def test_decoded_message_is_the_registered_class():
    assert type(decode_update(REALISTIC).message) is views.Message
    registry.register(views.Message, MyMessage)
    message = decode_update(REALISTIC).message
    assert type(message) is MyMessage
    assert message.__dict__ == {}
    assert message.shout == (message.caption or "").upper()
    assert message.describe() == f"#{message.message_id}"
    # nested and repeated: every Message the decoder builds
    assert type(message.reply_to_message) is MyMessage
    assert message.chat.__class__ is views.Chat


def test_reset_restores_the_default():
    registry.register(views.Message, MyMessage)
    old = decode_update(REALISTIC).message
    registry.register(views.Message, views.Message)
    assert type(decode_update(REALISTIC).message) is views.Message
    assert type(old) is MyMessage  # objects already built keep their class


def test_update_entry_points_and_constructed_children():
    class MyUpdate(views.Update):
        pass

    registry.register(views.Update, MyUpdate)
    registry.register(views.Message, PlainMessage)
    assert type(decode_update(REALISTIC)) is MyUpdate
    body = b'{"ok":true,"result":[' + REALISTIC + b"]}"
    (update,) = _core.decode.decode_updates_response(body)
    assert type(update) is MyUpdate
    assert type(update.message) is PlainMessage
    # a constructed parent materialises its children through the registry too
    constructed = views.Update(update_id=1, message=message_json(text="x"))
    assert type(constructed) is views.Update
    assert type(constructed.message) is PlainMessage
    # an instance passed in is kept as it is (D53)
    passed = views.Message(message_id=1, date=1700000000, chat=views.Chat(**CHAT))
    assert views.Update(update_id=1, message=passed).message is passed


def test_union_members_and_their_bases():
    class MyOrigin(views.MessageOriginUser):
        pass

    class MyInaccessible(views.InaccessibleMessage):
        pass

    registry.register(views.MessageOriginUser, MyOrigin)
    registry.register(views.InaccessibleMessage, MyInaccessible)
    origin = {
        "type": "user",
        "date": 1700000000,
        "sender_user": {"id": 2, "is_bot": False, "first_name": "B"},
    }
    message = decode_update(update_with(message=message_json(forward_origin=origin))).message
    assert type(message.forward_origin) is MyOrigin
    assert isinstance(message.forward_origin, views.MessageOrigin)
    query = {
        "id": "q",
        "from": {"id": 2, "is_bot": False, "first_name": "B"},
        "chat_instance": "c",
        "message": {"chat": CHAT, "message_id": 5, "date": 0},
    }
    inaccessible = decode_update(update_with(callback_query=query)).callback_query.message
    assert type(inaccessible) is MyInaccessible
    assert isinstance(inaccessible, views.MaybeInaccessibleMessage)


def test_bot_is_kept_on_registered_children():
    registry.register(views.Message, PlainMessage)
    bot = Bot()
    message = decode_update(REALISTIC, bot).message
    assert type(message) is PlainMessage
    assert bot in gc.get_referents(message)


# -- explicit classes ------------------------------------------------------------------------


def test_explicit_class_wins_at_the_root():
    registry.register(views.Message, MyMessage)
    data = message_json(text="hi")
    raw = json.dumps(data).encode()
    assert type(views.Message.from_json(raw)) is views.Message
    assert type(views.Message.from_dict(data)) is views.Message
    assert type(views.Message(message_id=1, date=1700000000, chat=CHAT)) is views.Message
    assert type(PlainMessage.from_json(raw)) is PlainMessage
    assert type(PlainMessage.from_dict(data)) is PlainMessage
    # from_* never run the subclass's __init__
    built = MyMessage.from_json(raw)
    assert type(built) is MyMessage
    assert type(built.replace(text="bye")) is MyMessage
    assert built.replace(text="bye").text == "bye"


def test_constructor_of_a_subclass():
    made = PlainMessage(message_id=1, date=1700000000, chat=CHAT, text="x")
    assert type(made) is PlainMessage
    assert made.text == "x"


def test_abstract_bases_have_no_constructor_and_no_model():
    for base in (views.MaybeInaccessibleMessage, views.MessageOrigin, views.TelegramObject):
        with pytest.raises(TypeError):
            base()
        with pytest.raises(TypeError, match="abstract"):
            base.from_json(b"{}")
        with pytest.raises(TypeError, match="not a concrete aiogram type"):
            registry.register(base, PlainMessage)


def test_a_crafted_model_cannot_reach_another_layout():
    class Forged(views.Message):
        _aiogram_model = views.User._aiogram_model

    user = b'{"id":1,"is_bot":false,"first_name":"A"}'
    with pytest.raises(TypeError, match="Forged is not a subclass of User"):
        Forged.from_json(user)
    with pytest.raises(TypeError, match="not a concrete aiogram type"):
        registry.register(Forged, Forged)


# -- validation and warnings -----------------------------------------------------------------


def test_register_validates_its_arguments():
    with pytest.raises(TypeError, match="not a subclass of Message"):
        registry.register(views.Message, views.User)
    with pytest.raises(TypeError, match="not a concrete aiogram type"):
        registry.register(PlainMessage, PlainMessage)
    with pytest.raises(TypeError):
        registry.register(views.Message, object())

    class Abstract(views.Message, metaclass=abc.ABCMeta):
        @abc.abstractmethod
        def handle(self) -> None: ...

    with pytest.raises(TypeError, match="Abstract is abstract"):
        registry.register(views.Message, Abstract)
    assert type(decode_update(REALISTIC).message) is views.Message


def test_replacing_a_subclass_warns_before_it_takes_effect():
    class Other(views.Message):
        pass

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        registry.register(views.Message, PlainMessage)
        registry.register(views.Message, PlainMessage)  # the same class again: silent
        with pytest.raises(RuntimeWarning, match=r"subclass PlainMessage with .*\.Other$"):
            registry.register(views.Message, Other)
    assert type(decode_update(REALISTIC).message) is PlainMessage
    with pytest.warns(RuntimeWarning, match="replacing the registered Message"):
        registry.register(views.Message, Other)
    assert type(decode_update(REALISTIC).message) is Other
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        registry.register(views.Message, views.Message)  # reset: silent


# -- semantics -------------------------------------------------------------------------------


def test_equality_is_class_strict():
    data = message_json(text="same")
    base, sub = views.Message.from_dict(data), PlainMessage.from_dict(data)
    assert base.to_json() == sub.to_json()
    assert base != sub
    assert sub != base
    assert (base == sub) is False
    assert sub == PlainMessage.from_dict(data)
    assert PlainMessage(**data) != views.Message(**data)
    # user state does not take part (D84: class + data)
    other = PlainMessage.from_dict(data)
    other.note = 1
    assert other == sub
    assert hash(other) == hash(sub)


def test_repr_names_the_class():
    message = PlainMessage.from_dict(message_json(text="x"))
    assert repr(message).startswith("PlainMessage(message_id=1, ")
    assert repr(views.Message.from_dict(message_json())).startswith("Message(")


def test_pickle_keeps_the_class_and_its_state():
    registry.register(views.Message, MyMessage)
    message = decode_update(REALISTIC).message
    message.tags = ["a"]
    loaded = pickle.loads(pickle.dumps(message))
    assert type(loaded) is MyMessage
    assert loaded == message
    assert loaded.tags == ["a"]
    # no state: no third element
    plain = PlainMessage.from_dict(message_json())
    assert len(plain.__reduce__()) == 2
    assert type(pickle.loads(pickle.dumps(plain))) is PlainMessage
    # a base-class object stays one, whatever is registered
    base = views.Message.from_dict(message_json())
    assert type(pickle.loads(pickle.dumps(base))) is views.Message


class Slotted(views.Message):
    __slots__ = ("flag",)


class Stateful(views.Message):
    def __getstate__(self):
        return {"seen": True}

    def __setstate__(self, state):
        self.__dict__["restored"] = state


def test_pickle_and_copy_of_slots_and_setstate():
    slotted = Slotted.from_dict(message_json())
    slotted.flag = 7
    for clone in (pickle.loads(pickle.dumps(slotted)), copy.copy(slotted), copy.deepcopy(slotted)):
        assert type(clone) is Slotted
        assert clone.flag == 7
    stateful = Stateful.from_dict(message_json())
    for clone in (
        pickle.loads(pickle.dumps(stateful)),
        copy.copy(stateful),
        copy.deepcopy(stateful),
    ):
        assert clone.restored == {"seen": True}


def test_pickle_loader_checks_the_class():
    with pytest.raises(TypeError, match="not a subclass of Message"):
        views._load(
            "Message", b'{"message_id":1,"date":1,"chat":{"id":1,"type":"private"}}', views.User
        )


def test_copy_keeps_data_and_bot_and_copies_state():
    registry.register(views.Message, PlainMessage)
    bot = Bot()
    message = decode_update(REALISTIC, bot).message
    assert copy.copy(message) is message  # no state: the object itself (B-06)
    assert copy.deepcopy(message) is message
    message.cache = [1]
    message.me = message
    shallow, deep = copy.copy(message), copy.deepcopy(message)
    for clone in (shallow, deep):
        assert type(clone) is PlainMessage
        assert clone is not message
        assert clone == message
        assert clone.raw_json == message.raw_json
        assert bot in gc.get_referents(clone)
    assert shallow.cache is message.cache
    assert deep.cache == [1]
    assert deep.cache is not message.cache
    assert deep.me is deep  # a cycle in the state points at the copy


def test_a_cycle_through_user_state_is_collected():
    registry.register(views.Message, PlainMessage)
    message = decode_update(REALISTIC).message
    message.me = message
    ref = weakref.ref(message)
    del message
    gc.collect()
    assert ref() is None


# -- hierarchy -------------------------------------------------------------------------------


def test_hierarchy_matches_3x():
    """Every spike type's bases, as in `aiogram/types/*.py`, minus `MutableTelegramObject` (D15)."""
    from aiogram import types as types3

    names = {*ABSTRACT, *(cls.__name__ for cls in CONCRETE)}
    for cls in CONCRETE:
        old = getattr(types3, cls.__name__)
        expected = [base.__name__ for base in old.__mro__ if base.__name__ in names]
        actual = [base.__name__ for base in cls.__mro__ if base is not object]
        assert actual == expected, cls
    assert issubclass(views.Message, views.MaybeInaccessibleMessage)
    assert issubclass(views.MessageOriginChannel, views.MessageOrigin)
    assert not issubclass(views.User, views.MaybeInaccessibleMessage)


def test_secondary_base_through_abc_register():
    """D83: a further base is an ABC that registers the type (test-only base)."""

    class Formattable(abc.ABC):  # noqa: B024  a marker base, as the generator emits
        pass

    Formattable.register(views.MessageEntity)
    registry.register(views.Message, PlainMessage)
    entities = decode_update(REALISTIC).message.caption_entities
    assert entities
    assert all(isinstance(entity, Formattable) for entity in entities)
    assert issubclass(views.MessageEntity, Formattable)

    class MyEntity(views.MessageEntity):
        pass

    assert issubclass(MyEntity, Formattable)
    assert not isinstance(decode_update(REALISTIC).message, Formattable)


# -- free-threading --------------------------------------------------------------------------


def test_register_while_decoding():
    """Readers never block and see one of the published classes (cp314t: no GIL)."""
    stop = threading.Event()
    seen: set[type] = set()
    errors: list[BaseException] = []

    def decode() -> None:
        try:
            while not stop.is_set():
                seen.add(type(decode_update(REALISTIC).message))
        except BaseException as e:  # noqa: BLE001  reported below
            errors.append(e)

    threads = [threading.Thread(target=decode) for _ in range(8)]
    for thread in threads:
        thread.start()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for i in range(2000):
            registry.register(views.Message, (PlainMessage, MyMessage, views.Message)[i % 3])
    stop.set()
    for thread in threads:
        thread.join()
    assert not errors
    assert seen <= {views.Message, PlainMessage, MyMessage}


def test_copy_of_a_failed_update_subclass_is_itself():
    class MyUpdate(views.Update):
        pass

    registry.register(views.Update, MyUpdate)
    failed = decode_update(b'{"update_id":1,"message":{"message_id":"x"}}')
    assert type(failed) is MyUpdate
    assert failed.decode_error is not None
    failed.note = 1
    assert copy.copy(failed) is failed
    assert copy.deepcopy(failed) is failed
    assert repr(failed).endswith("MyUpdate(<failed>)")


def test_copy_keeps_children_and_their_state():
    class MyChat(views.Chat):
        pass

    chat = MyChat(**CHAT)
    chat.note = "keep"
    message = PlainMessage(message_id=1, date=1700000000, chat=chat, text="x")
    assert message.chat is chat
    message.tag = 1
    shallow, deep = copy.copy(message), copy.deepcopy(message)
    assert shallow.chat is chat
    assert type(deep.chat) is MyChat
    assert deep.chat is not chat
    assert deep.chat.note == "keep"
    assert deep.text == "x"


def test_register_rejects_a_subclass_with_another_model():
    class Forged(views.Message):
        _aiogram_model = views.User._aiogram_model

    with pytest.raises(TypeError, match="Forged overrides the model of Message"):
        registry.register(views.Message, Forged)


def test_copy_propagates_a_failing_setstate_lookup():
    class Odd(views.Message):
        def __getattr__(self, name):
            raise LookupError(name)

    odd = Odd.from_dict(message_json())
    odd.tag = 1
    with pytest.raises(LookupError, match="__setstate__"):
        copy.copy(odd)


def test_as_keeps_the_subclass():
    class MyUpdate(views.Update):
        pass

    registry.register(views.Update, MyUpdate)
    registry.register(views.Message, PlainMessage)
    bot = Bot()
    update = decode_update(REALISTIC)
    bound = update.as_(bot)
    assert type(bound) is MyUpdate
    assert type(bound.message) is PlainMessage
    assert type(bound.message.as_(None)) is PlainMessage
    assert type(MyMessage.from_dict(message_json()).as_(bot)) is MyMessage

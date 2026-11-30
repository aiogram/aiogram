"""B-10: the `*_ext.rs` helpers (`User.full_name` / `mention_html`, `Message.html_text`) against 3.x."""

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from aiogram import _core
from aiogram import types as v3

decode_update = _core.decode.decode_update

ROOT = Path(__file__).parents[2]
CORPUS = ROOT / "benchmarks" / "corpus" / "wire"
EXT = ROOT / "crates" / "aiogram-core" / "src" / "views" / "types"
if not CORPUS.exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)


def message(**fields):
    return {"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}, **fields}


def native(msg: dict):
    update = decode_update(json.dumps({"update_id": 1, "message": msg}).encode())
    assert update.decode_error is None
    return update.message


def user(first: str, last: str | None = None, uid: int = 42) -> dict:
    data = {"id": uid, "is_bot": False, "first_name": first}
    if last is not None:
        data["last_name"] = last
    return data


NAMES = [
    ("Ann", None),
    ("Ann", ""),
    ("Ann", "Lee"),
    ("<b>", "&amp;"),
    ('"quoted"', "'single'"),
    ("a > b", "c < d & e"),
    ("👩‍💻 dev", "𝔘𝔫𝔦"),
    ("", "only last"),
]


@pytest.mark.parametrize(("first", "last"), NAMES)
def test_user_helpers_equal_3x(first: str, last: str | None):
    data = user(first, last)
    view = native(message(**{"from": data})).from_user
    ref = v3.User.model_validate(data)
    assert view.full_name == ref.full_name
    assert view.mention_html() == ref.mention_html()
    for name in ("x & <y>", "", "👍 'q' \"q\""):
        assert view.mention_html(name) == ref.mention_html(name)
        assert view.mention_html(name=name) == ref.mention_html(name=name)
    assert view.mention_html(None) == ref.mention_html(None)


def test_mention_html_escapes_a_name_with_a_lone_surrogate_as_3x():
    data = user("Ann")
    view = native(message(**{"from": data})).from_user
    ref = v3.User.model_validate(data)
    for name in ("\ud800", "<\udfff & >"):
        assert view.mention_html(name) == ref.mention_html(name)


def test_mention_html_rejects_a_non_str_name():
    view = native(message(**{"from": user("Ann")})).from_user
    with pytest.raises(TypeError):
        view.mention_html(1)


def corpus_messages(node):
    if isinstance(node, dict):
        if {"message_id", "date", "chat"} <= node.keys():
            yield node
        for value in node.values():
            yield from corpus_messages(value)
    elif isinstance(node, list):
        for item in node:
            yield from corpus_messages(item)


def test_html_text_equals_3x_on_the_corpus():
    compared = 0
    for path in sorted(CORPUS.glob("*.json")):
        data = json.loads(path.read_bytes())
        if path.name.startswith(("entities.", "formatting.")):
            found = [
                message(**data),
                message(caption=data["text"], caption_entities=data["entities"]),
            ]
        else:
            found = list(corpus_messages(data))
        for msg in found:
            try:
                ref = v3.Message.model_validate(msg)
            except ValidationError:
                continue  # malformed on purpose (update.malformed-member, ...)
            update = decode_update(json.dumps({"update_id": 1, "message": msg}).encode())
            if update.decode_error is not None:
                continue  # update.deep-nesting is past the depth guard
            assert update.message.html_text == ref.html_text, (path.name, msg.get("message_id"))
            compared += bool(msg.get("entities") or msg.get("caption_entities"))
    # 143 corpus messages with entities, plus 2 entity inputs as text and as caption
    assert compared >= 147


def e(kind: str, offset: int, length: int, **extra) -> dict:
    return {"type": kind, "offset": offset, "length": length, **extra}


TEXT = "abcdefgh"
CASES = {
    # every 3.x HtmlDecoration.apply_entity branch
    "passthrough": (
        "/start @bot #tag $USD a@b.c +1 4242 EQ https://x",
        [
            e("bot_command", 0, 6),
            e("mention", 7, 4),
            e("hashtag", 12, 4),
            e("cashtag", 17, 4),
            e("email", 22, 5),
            e("phone_number", 28, 2),
            e("bank_card_number", 31, 4),
            e("ton_address", 36, 2),
            e("url", 39, 9),
        ],
    ),
    "simple tags": (
        "b i c u s p q",
        [
            e("bold", 0, 1),
            e("italic", 2, 1),
            e("code", 4, 1),
            e("underline", 6, 1),
            e("strikethrough", 8, 1),
            e("spoiler", 10, 1),
            e("blockquote", 12, 1),
        ],
    ),
    "expandable blockquote": ("quote <it>", [e("expandable_blockquote", 0, 10)]),
    "pre": ("x = 1 < 2", [e("pre", 0, 9)]),
    "pre, empty language": ("x = 1", [e("pre", 0, 5, language="")]),
    "pre with language": ("x = 1", [e("pre", 0, 5, language='py"<&>')]),
    "text mention": ("Ann", [e("text_mention", 0, 3, user=user("Ann"))]),
    "text link": ("go", [e("text_link", 0, 2, url="https://x.y/?a=1&b='<2>'")]),
    "text link without url": ("go", [e("text_link", 0, 2)]),
    "custom emoji": ("👍", [e("custom_emoji", 0, 2, custom_emoji_id="5368324170671202286")]),
    "custom emoji without id": ("👍", [e("custom_emoji", 0, 2)]),
    "date time": ("now", [e("date_time", 0, 3, unix_time=1763424000, date_time_format="wDT")]),
    "date time, empty format": ("now", [e("date_time", 0, 3, unix_time=1, date_time_format="")]),
    "date time without unix_time": ("now", [e("date_time", 0, 3)]),
    "unknown type quotes its inner HTML": ("a<b", [e("future_type", 0, 3), e("bold", 1, 1)]),
    # layouts
    "no entities": ("plain <text> & more", []),
    "nested": (TEXT, [e("bold", 0, 8), e("italic", 2, 4), e("code", 3, 1)]),
    "same offset, longer first": (TEXT, [e("bold", 2, 4), e("italic", 2, 2)]),
    "same offset, shorter first (3.x repeats text)": (TEXT, [e("bold", 2, 2), e("italic", 2, 4)]),
    "partial overlap (3.x repeats text)": (TEXT, [e("bold", 0, 5), e("italic", 3, 5)]),
    "overlap inside a child": (TEXT, [e("bold", 0, 8), e("italic", 1, 3), e("code", 2, 4)]),
    "unsorted input": (TEXT, [e("italic", 5, 2), e("bold", 0, 2)]),
    "zero length at 0 (3.x wraps the text)": (TEXT, [e("bold", 0, 0)]),
    "zero length inside": (TEXT, [e("bold", 3, 0)]),
    "past the end": (TEXT, [e("bold", 6, 10)]),
    "starts past the end": (TEXT, [e("bold", 20, 2)]),
    "surrogate pairs": ("a😀b𝔘c", [e("bold", 1, 2), e("italic", 3, 4), e("code", 4, 2)]),
    "adjacent": (TEXT, [e("bold", 0, 2), e("italic", 2, 2), e("code", 4, 4)]),
}


@pytest.mark.parametrize("name", CASES)
def test_html_text_equals_3x_on_hand_cases(name: str):
    text, entities = CASES[name]
    for msg in (
        message(text=text, entities=entities),
        message(caption=text, caption_entities=entities),
    ):
        assert native(msg).html_text == v3.Message.model_validate(msg).html_text


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"text": ""},
        {"text": "", "caption": "cap", "caption_entities": [e("bold", 0, 3)]},
        {"text": "txt", "caption": "cap", "caption_entities": [e("bold", 0, 3)]},
        {"text": "txt", "entities": [], "caption_entities": [e("bold", 0, 2)]},
        {"caption": "cap"},
    ],
)
def test_html_text_picks_text_and_entities_as_3x(fields: dict):
    msg = message(**fields)
    assert native(msg).html_text == v3.Message.model_validate(msg).html_text


def test_html_text_deep_nesting_has_no_recursion_limit():
    n = 5000
    msg = message(text="x", entities=[e("bold", 0, 1)] * n)
    assert native(msg).html_text == "<b>" * n + "x" + "</b>" * n


@pytest.mark.parametrize(
    ("text", "entities", "match"),
    [
        (TEXT, [e("bold", -1, 2)], "negative"),
        (TEXT, [e("bold", 1, -2)], "negative"),
        ("a😀b", [e("bold", 0, 2)], "surrogate pair"),
        ("Ann", [e("text_mention", 0, 3)], "no user"),
    ],
)
def test_html_text_malformed_entities_raise_value_error(text, entities, match):
    with pytest.raises(ValueError, match=match):
        native(message(text=text, entities=entities)).html_text


def test_html_text_split_surrogate_pair_raises_in_3x_too():
    msg = message(text="a😀b", entities=[e("bold", 0, 2)])
    with pytest.raises(ValueError):  # 3.x: UnicodeDecodeError
        v3.Message.model_validate(msg).html_text


# ---- stub fragments (Q8): each `<type>_ext.pyi` class body sits verbatim in views.pyi ----


def class_block(stub: str, name: str) -> str:
    match = re.search(rf"^class {name}\b.*?:\n(.*?)(?=^\S|\Z)", stub, re.M | re.S)
    assert match, name
    return match.group(1)


@pytest.mark.parametrize("fragment", sorted(EXT.glob("*_ext.pyi")), ids=lambda p: p.name)
def test_ext_fragment_is_verbatim_in_views_stub(fragment: Path):
    text = fragment.read_text(encoding="utf-8")
    (name,) = re.findall(r"^class (\w+):", text, re.M)
    body = text.split(f"class {name}:\n", 1)[1]
    assert body.strip()
    views = (ROOT / "aiogram" / "_core" / "views.pyi").read_text(encoding="utf-8")
    assert body.rstrip("\n") in class_block(views, name)


def test_every_ext_file_has_a_fragment():
    rust = {p.stem for p in EXT.glob("*_ext.rs")}
    stubs = {p.stem for p in EXT.glob("*_ext.pyi")}
    assert rust == stubs
    assert {"user_ext", "message_ext"} <= rust

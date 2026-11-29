"""
The single-pass entity unparsing and ``Text.render`` against the algorithms they replaced (3x-17).

The oracles below are the 3.34 implementations, kept as they were. Random layouts (seeded stdlib
``random``) cover nesting, same offsets, overlaps, zero lengths, entities past the end of the text
and surrogate pairs.
"""

import random
from functools import partial

import pytest

from aiogram.types import MessageEntity, User
from aiogram.utils import formatting
from aiogram.utils.formatting import Text, sizeof
from aiogram.utils.text_decorations import (
    TextDecoration,
    add_surrogates,
    html_decoration,
    markdown_decoration,
    remove_surrogates,
)


def oracle_unparse(decoration, text, entities, offset=None, length=None):
    if offset is None:
        offset = 0
    length = length or len(text)

    for index, entity in enumerate(entities):
        if entity.offset * 2 < offset:
            continue
        if entity.offset * 2 > offset:
            yield decoration.quote(remove_surrogates(text[offset : entity.offset * 2]))
        start = entity.offset * 2
        offset = entity.offset * 2 + entity.length * 2

        sub_entities = list(
            filter(lambda e: e.offset * 2 < (offset or 0), entities[index + 1 :]),
        )
        yield decoration.apply_entity(
            entity,
            "".join(oracle_unparse(decoration, text, sub_entities, offset=start, length=offset)),
        )

    if offset < length:
        yield decoration.quote(remove_surrogates(text[offset:length]))


def oracle_nodes(text, entities, offset=None, length=None):
    if offset is None:
        offset = 0
    length = length or len(text)

    for index, entity in enumerate(entities):
        if entity.offset * 2 < offset:
            continue
        if entity.offset * 2 > offset:
            yield remove_surrogates(text[offset : entity.offset * 2])
        start = entity.offset * 2
        offset = entity.offset * 2 + entity.length * 2

        sub_entities = list(filter(lambda e: e.offset * 2 < (offset or 0), entities[index + 1 :]))
        yield formatting._apply_entity(
            entity,
            *oracle_nodes(text, sub_entities, offset=start, length=offset),
        )

    if offset < length:
        yield remove_surrogates(text[offset:length])


def oracle_render(node, *, _offset=0, _sort=True, _collect_entities=True):
    text = ""
    entities = []
    offset = _offset

    for child in node._body:
        if not isinstance(child, Text):
            child = str(child)
            text += child
            offset += sizeof(child)
        else:
            # The old code called child.render(); Text.render itself was this function.
            child_render = child.render if type(child).render is not Text.render else None
            child_text, child_entities = (child_render or partial(oracle_render, child))(
                _offset=offset,
                _sort=False,
                _collect_entities=_collect_entities,
            )
            text += child_text
            offset += sizeof(child_text)
            if _collect_entities:
                entities.extend(child_entities)

    if _collect_entities and node.type:
        entities.insert(0, node._render_entity(offset=_offset, length=offset - _offset))

    if _collect_entities and _sort:
        entities.sort(key=lambda entity: entity.offset)

    return text, entities


ALPHABET = "ab <>&\"'_*[]()~`>#+-=|{}.!\\\n\ré😀🇺"
EXTRA = {
    "text_link": {"url": "https://e.x/?a=1&b=<)>\\"},
    "text_mention": {"user": User(id=42, is_bot=False, first_name="A")},
    "custom_emoji": {"custom_emoji_id": "1"},
    "date_time": {"unix_time": 1795129200, "date_time_format": "wDT"},
}
TYPES = [
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "spoiler",
    "code",
    "pre",
    "blockquote",
    "expandable_blockquote",
    "mention",
    "url",
    *EXTRA,
]


def random_layout(rnd: random.Random) -> tuple[str, list[MessageEntity]]:
    text = "".join(rnd.choice(ALPHABET) for _ in range(rnd.randint(0, 30)))
    # Code-point boundaries in UTF-16 units, plus two past the end: Telegram never splits a pair.
    bounds, size = [0], 0
    for char in text:
        size += sizeof(char)
        bounds.append(size)
    bounds += [size + 1, size + 2]

    entities = []
    for _ in range(rnd.randint(0, 10)):
        start = rnd.choice(bounds)
        stop = rnd.choice([b for b in bounds if b >= start])
        if rnd.random() < 0.3 and entities:  # same offset as an earlier entity
            start = entities[-1].offset
            stop = max(stop, start)
        type_ = rnd.choice(TYPES)
        extra = dict(EXTRA.get(type_, {}))
        if type_ == "pre":
            extra["language"] = rnd.choice([None, "py", "a b"])
        entities.append(MessageEntity(type=type_, offset=start, length=stop - start, **extra))
    return text, entities


LAYOUTS = [random_layout(random.Random(seed)) for seed in range(1500)]


@pytest.mark.parametrize("decoration", [html_decoration, markdown_decoration])
def test_unparse_matches_oracle(decoration: TextDecoration):
    for text, entities in LAYOUTS:
        ordered = sorted(entities, key=lambda item: item.offset)
        expected = "".join(oracle_unparse(decoration, add_surrogates(text), ordered))
        assert decoration.unparse(text, entities) == expected, (text, entities)


def test_from_entities_and_render_match_oracle():
    for text, entities in LAYOUTS:
        ordered = sorted(entities, key=lambda item: item.offset)
        node = Text.from_entities(text, entities)
        expected = Text(*oracle_nodes(add_surrogates(text), ordered))
        assert node.as_pretty_string() == expected.as_pretty_string(), (text, entities)

        rendered = node.render()
        assert rendered == oracle_render(node), (text, entities)
        assert len(node) == sizeof(rendered[0])
        assert node.render(_offset=3, _sort=False) == oracle_render(node, _offset=3, _sort=False)
        assert node.render(_collect_entities=False) == (rendered[0], [])


def test_deep_nesting_has_no_recursion_limit():
    # The former recursive implementation raised RecursionError on this depth.
    depth = 5000
    text = "x" * (2 * depth)
    entities = [MessageEntity(type="bold", offset=i, length=2 * (depth - i)) for i in range(depth)]
    html = html_decoration.unparse(text, entities)
    assert html == "<b>x" * depth + "x</b>" * depth


def test_negative_offset_is_skipped_as_before():
    text = "abcdef"
    entities = [
        MessageEntity(type="italic", offset=-2, length=4),
        MessageEntity(type="bold", offset=1, length=2),
    ]
    for decoration in (html_decoration, markdown_decoration):
        expected = "".join(oracle_unparse(decoration, add_surrogates(text), entities))
        assert decoration.unparse(text, entities) == expected
    expected_node = Text(*oracle_nodes(add_surrogates(text), entities))
    assert (
        Text.from_entities(text, entities).as_pretty_string() == expected_node.as_pretty_string()
    )


class Delegating(Text):
    def render(self, **kwargs):
        return Text("hello", formatting.Bold("!")).render(**kwargs)


class Extending(formatting.Bold):
    def render(self, **kwargs):
        text, entities = super().render(**kwargs)
        return text.upper(), entities


class ExtendingChild(Extending):
    pass


@pytest.mark.parametrize("node", [Delegating(), Extending("ab😀"), ExtendingChild("cd")])
def test_render_override_is_kept_when_nested(node):
    for tree in (Text("x", node, "y"), formatting.Italic(node)):
        assert tree.render() == oracle_render(tree)
        assert len(tree) == sizeof(oracle_render(tree)[0])
    assert len(node) == sizeof(node.render()[0])

"""
Generate the entity reference corpus (``benchmarks/corpus/entities/``, 3x-17).

Usage::

    <python> -I benchmarks/record/entities.py [--corpus benchmarks/corpus] [--author NAME]

Each case is a text with its entities and the output of ``html_decoration.unparse`` and
``markdown_decoration.unparse`` from the aiogram that ``<python>`` imports. Run it with the
interpreter of the release (or commit) that is the reference, e.g. a ``.benchmarks/venvs/<sha>``
venv from ``python -m benchmarks compare``. The script reads nothing else from this repository.

The corpus is append-only: a case whose file exists with other bytes is an error (a changed input
or output gets a new case name). A new case gets its file and a ``[[input]]`` entry appended to
``MANIFEST.toml``.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import aiogram
from aiogram.types import MessageEntity
from aiogram.utils.text_decorations import html_decoration, markdown_decoration

USER = {"id": 100000001, "is_bot": False, "first_name": "Alice"}
URL_SPECIAL = 'https://example.com/a_b?x=1&y=<2>&z="3"#(4)\\5'
HTML_SPECIAL = "a < b & c > d \"q\" 'r'"
MD_SPECIAL = "_*[]()~`>#+-=|{}.!\\"


def e(type_: str, offset: int, length: int, **extra: Any) -> dict[str, Any]:
    return {"type": type_, "offset": offset, "length": length, **extra}


# (name, text, entities, notes). Offsets and lengths are UTF-16 code units, as Telegram sends them.
CASES: list[tuple[str, str, list[dict[str, Any]], str]] = [
    # Plain text and quoting
    ("plain.empty", "", [], "Empty text, no entities."),
    ("plain.ascii", "Hello, world", [], "Plain text, no entities."),
    ("plain.html-special", HTML_SPECIAL, [], "HTML-special characters outside entities."),
    ("plain.markdown-special", MD_SPECIAL, [], "Every MarkdownV2-special character."),
    (
        "plain.newlines",
        "line 1\nline 2\r\nline 3\n",
        [],
        "Newlines, a CRLF and a trailing newline.",
    ),
    # One entity of each type
    ("single.bold", "a bold b", [e("bold", 2, 4)], "Bold in the middle."),
    ("single.italic", "an italic", [e("italic", 3, 6)], "Italic at the end."),
    ("single.underline", "underline!", [e("underline", 0, 9)], "Underline at the start."),
    ("single.strikethrough", "x strike", [e("strikethrough", 2, 6)], "Strikethrough."),
    ("single.spoiler", "spoiler", [e("spoiler", 0, 7)], "Spoiler over the whole text."),
    ("single.code", f"run {MD_SPECIAL}", [e("code", 4, 19)], "Code over special characters."),
    ("single.pre", "def f():\n    return 1", [e("pre", 0, 21)], "Pre without a language."),
    (
        "single.pre-language",
        "print(1 < 2)",
        [e("pre", 0, 12, language="python")],
        "Pre with a language.",
    ),
    (
        "single.pre-language-space",
        "x = 1",
        [e("pre", 0, 5, language="py thon")],
        "Pre with a language holding a space: MarkdownV2 falls back to plain pre.",
    ),
    (
        "single.text-link",
        "see docs now",
        [e("text_link", 4, 4, url="https://docs.aiogram.dev/en/latest/")],
        "Text link.",
    ),
    (
        "single.text-link-escaping",
        "see docs now",
        [e("text_link", 4, 4, url=URL_SPECIAL)],
        'Text link whose URL holds & < > " ( ) \\ and #, which both decorations escape.',
    ),
    ("single.text-mention", "hi Alice!", [e("text_mention", 3, 5, user=USER)], "Text mention."),
    (
        "single.custom-emoji",
        "ok 👍 ok",
        [e("custom_emoji", 3, 2, custom_emoji_id="5368324170671202286")],
        "Custom emoji over a surrogate pair.",
    ),
    ("single.blockquote", "quoted text", [e("blockquote", 0, 11)], "Blockquote, one line."),
    (
        "single.blockquote-multiline",
        "one\ntwo\nthree\n",
        [e("blockquote", 0, 14)],
        "Blockquote over three lines and the trailing newline.",
    ),
    (
        "single.expandable-blockquote",
        "first\nsecond",
        [e("expandable_blockquote", 0, 12)],
        "Expandable blockquote, two lines.",
    ),
    (
        "single.date-time",
        "at noon",
        [e("date_time", 3, 4, unix_time=1795129200)],
        "Date-time without a format.",
    ),
    (
        "single.date-time-format",
        "at noon",
        [e("date_time", 3, 4, unix_time=1795129200, date_time_format="wDT")],
        "Date-time with a format.",
    ),
    # Entities both decorations leave as text
    (
        "unchanged.all",
        "@alice #tag $USD /start https://a.b x@y.z +10000000000 4000000000000002 UQAA",
        [
            e("mention", 0, 6),
            e("hashtag", 7, 4),
            e("cashtag", 12, 4),
            e("bot_command", 17, 6),
            e("url", 24, 11),
            e("email", 36, 5),
            e("phone_number", 42, 12),
            e("bank_card_number", 55, 16),
            e("ton_address", 72, 4),
        ],
        "Every entity type that renders as its (quoted) text.",
    ),
    (
        "unchanged.mention-in-bold",
        "hi @alice_b",
        [e("bold", 0, 11), e("mention", 3, 8)],
        "Mention with a MarkdownV2-special underscore inside bold.",
    ),
    # Nesting
    ("nested.two", "bold italic", [e("bold", 0, 11), e("italic", 5, 6)], "Italic inside bold."),
    (
        "nested.three",
        "a b c d e",
        [e("bold", 0, 9), e("italic", 2, 5), e("underline", 4, 1)],
        "Three levels, text before and after each child.",
    ),
    (
        "nested.siblings",
        "x one two three y",
        [e("bold", 2, 13), e("italic", 2, 3), e("code", 6, 3), e("spoiler", 10, 5)],
        "Three siblings inside one parent.",
    ),
    (
        "nested.deep-10",
        "0123456789abcdefghij",
        [
            e(t, i, 20 - 2 * i)
            for i, t in enumerate(
                [
                    "bold",
                    "italic",
                    "underline",
                    "strikethrough",
                    "spoiler",
                    "bold",
                    "italic",
                    "underline",
                    "strikethrough",
                    "spoiler",
                ],
            )
        ],
        "Ten nested levels, each one unit in from both sides.",
    ),
    (
        "nested.link-in-bold",
        "read the docs",
        [e("bold", 0, 13), e("text_link", 9, 4, url="https://example.com/?a=1&b=2")],
        "Text link inside bold.",
    ),
    (
        "nested.bold-in-link",
        "read the docs",
        [e("text_link", 0, 13, url="https://example.com/"), e("bold", 5, 3)],
        "Bold inside a text link.",
    ),
    (
        "nested.blockquote-mixed",
        "Title\nbody with code\nend",
        [e("blockquote", 0, 24), e("bold", 0, 5), e("code", 16, 4)],
        "Bold and code inside a multi-line blockquote.",
    ),
    (
        "nested.expandable-mixed",
        "head\n" + HTML_SPECIAL,
        [e("expandable_blockquote", 0, 26), e("italic", 5, 5)],
        "Italic over HTML-special text inside an expandable blockquote.",
    ),
    (
        "nested.spoiler-strike",
        "secret plan",
        [e("spoiler", 0, 11), e("strikethrough", 0, 6)],
        "Strikethrough inside a spoiler, both at offset 0.",
    ),
    (
        "nested.pre-in-blockquote",
        "> x\ncode",
        [e("blockquote", 0, 8), e("pre", 4, 4, language="sh")],
        "Pre with a language inside a blockquote.",
    ),
    # Same offset
    (
        "same-offset.longer-first",
        "abcdef",
        [e("bold", 0, 6), e("italic", 0, 3)],
        "Same offset, the longer entity first.",
    ),
    (
        "same-offset.shorter-first",
        "abcdef",
        [e("italic", 0, 3), e("bold", 0, 6)],
        "Same offset, the shorter entity first (input order decides the parent).",
    ),
    (
        "same-offset.equal",
        "abcdef",
        [e("bold", 1, 4), e("italic", 1, 4)],
        "Two entities with the same offset and length.",
    ),
    (
        "same-offset.three",
        "abcdefgh",
        [e("bold", 0, 8), e("italic", 0, 5), e("underline", 0, 2)],
        "Three entities at offset 0, longest first.",
    ),
    (
        "same-offset.inner",
        "x abcdef y",
        [e("bold", 0, 10), e("italic", 2, 6), e("code", 2, 3)],
        "Two entities at the same inner offset.",
    ),
    (
        "same-offset.after-parent-start",
        "Status: build 42",
        [e("bold", 0, 16), e("italic", 8, 8), e("underline", 8, 5), e("spoiler", 8, 2)],
        "Same-offset nesting below an outer entity (the #1919 layout).",
    ),
    # Overlapping (not nested): pinned as the reference renders them
    (
        "overlap.partial",
        "abcdefgh",
        [e("bold", 0, 5), e("italic", 3, 5)],
        "Italic starts inside bold and ends after it.",
    ),
    (
        "overlap.chain",
        "abcdefghij",
        [e("bold", 0, 4), e("italic", 2, 4), e("underline", 4, 4)],
        "Three entities each overlapping the next.",
    ),
    (
        "overlap.out-of-parent",
        "abcdefghij",
        [e("bold", 0, 8), e("italic", 2, 3), e("code", 4, 6)],
        "A grandchild-level entity that runs past its parent.",
    ),
    (
        "overlap.link-across-lines",
        "line one\nline two",
        [e("blockquote", 0, 8), e("text_link", 5, 8, url="https://example.com/?a=<1>")],
        "Text link overlapping the end of a blockquote.",
    ),
    # Surrogate pairs
    (
        "surrogate.bold-emoji",
        "go 🚀 now",
        [e("bold", 3, 2)],
        "Bold over one emoji (a surrogate pair).",
    ),
    (
        "surrogate.after-emoji",
        "🚀🚀 text",
        [e("italic", 5, 4)],
        "Entity after two emoji: UTF-16 offsets differ from str offsets.",
    ),
    (
        "surrogate.flag",
        "flag 🇺🇦 here",
        [e("bold", 5, 4)],
        "A flag: two regional indicators, two surrogate pairs.",
    ),
    (
        "surrogate.zwj",
        "fam 👨‍👩‍👧 x",
        [e("spoiler", 4, 8)],
        "A ZWJ sequence: three surrogate pairs and two ZWJ code units.",
    ),
    (
        "surrogate.mixed-nested",
        "é𝔘ñ 😀 Ж 𝕏",
        [e("bold", 0, 12), e("italic", 1, 2), e("code", 5, 2), e("underline", 10, 2)],
        "Nested entities over BMP and non-BMP characters.",
    ),
    (
        "surrogate.custom-emoji-in-text",
        "Hi @alice_example 👋, run `make lint`",
        [
            e("mention", 3, 14),
            e("custom_emoji", 18, 2, custom_emoji_id="5368324170671202286"),
            e("code", 27, 9),
        ],
        "Custom emoji between other entities.",
    ),
    # Empty nodes and zero lengths
    (
        "empty.zero-length-first",
        "abc",
        [e("bold", 0, 0)],
        "Zero-length entity at offset 0: the reference renders the whole text inside it and "
        "again after it (empty first node). Pinned as is.",
    ),
    (
        "empty.zero-length-middle",
        "abc",
        [e("bold", 1, 0)],
        "Zero-length entity inside the text: an empty element.",
    ),
    (
        "empty.zero-length-end",
        "abc",
        [e("italic", 3, 0)],
        "Zero-length entity at the end of the text.",
    ),
    (
        "empty.text-with-entity",
        "",
        [e("blockquote", 0, 0)],
        "Empty text with a zero-length entity.",
    ),
    (
        "empty.first-text-node",
        "bold rest",
        [e("bold", 0, 4)],
        "Entity at offset 0: no text node before it.",
    ),
    (
        "empty.whole-text",
        "whole",
        [e("bold", 0, 5), e("italic", 0, 5)],
        "Entities that cover the whole text leave no text node around them.",
    ),
    # Bounds and ordering
    (
        "bounds.past-end",
        "short",
        [e("bold", 2, 10)],
        "Entity longer than the text.",
    ),
    (
        "bounds.unsorted",
        "one two three",
        [e("code", 8, 5), e("bold", 0, 3), e("italic", 4, 3)],
        "Entities given out of offset order (unparse sorts them).",
    ),
    (
        "bounds.adjacent",
        "aabbcc",
        [e("bold", 0, 2), e("italic", 2, 2), e("underline", 4, 2)],
        "Adjacent entities with no text between them.",
    ),
]


def render(text: str, entities: list[dict[str, Any]]) -> bytes:
    models = [MessageEntity(**entity) for entity in entities]
    case = {
        "text": text,
        "entities": entities,
        "html": html_decoration.unparse(text, models),
        "markdown": markdown_decoration.unparse(text, models),
    }
    return (json.dumps(case, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def manifest_entry(case_id: str, path: str, data: bytes, notes: str, author: str) -> str:
    provenance = (
        f'{{ source = "hand", date = "{datetime.datetime.now(datetime.UTC).date().isoformat()}", '
        f'aiogram = "{aiogram.__version__}", bot_api = "{aiogram.__api_version__}", '
        f"author = {json.dumps(author)} }}"
    )
    return (
        f'\n[[input]]\nid = "{case_id}"\nkind = "entities"\npath = "{path}"\n'
        f'sha256 = "{hashlib.sha256(data).hexdigest()}"\nprovenance = {provenance}\n'
        f"notes = {json.dumps(notes, ensure_ascii=False)}\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=Path(__file__).parent.parent / "corpus")
    parser.add_argument(
        "--author", default=None, help="provenance author (default: git user.name)"
    )
    args = parser.parse_args()
    author = (
        args.author
        or subprocess.run(
            ["git", "config", "user.name"], capture_output=True, text=True, check=True
        ).stdout.strip()
    )

    manifest_path = args.corpus / "MANIFEST.toml"
    listed = {entry["id"] for entry in tomllib.loads(manifest_path.read_text("utf-8"))["input"]}
    rendered = []
    for name, text, entities, notes in CASES:  # render everything before writing anything
        case_id = f"entities.ref.{name}"
        try:
            rendered.append((case_id, f"entities/{name}.json", render(text, entities), notes))
        except UnicodeDecodeError as exc:  # an offset splits a surrogate pair
            sys.stderr.write(f"{case_id}: {exc}\n")
            return 1

    appended, failed = [], False
    for case_id, path, data, notes in rendered:
        target = args.corpus / path
        if target.exists() and target.read_bytes() != data:
            sys.stderr.write(f"{case_id}: pinned file differs, add a new case instead\n")
            failed = True
            continue
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
        if case_id not in listed:
            appended.append(manifest_entry(case_id, path, data, notes, author))
    if appended:
        with manifest_path.open("a", encoding="utf-8", newline="\n") as manifest:
            manifest.write("".join(appended))
    sys.stderr.write(f"{len(CASES)} cases, {len(appended)} new\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

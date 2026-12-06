"""B-09 differential check: the native ``SendMessage`` JSON body against the 3x-09 body.

The oracle is the tag's (``v4-baseline/3.x-optimised``) ``BaseSession._build_json_body``, copied
below over this tree's ``BaseSession.prepare_value``, which is the same function on the tag. Both
sides get the same keyword arguments (plain dicts for nested objects) and bot defaults; the
bodies are compared as parsed JSON. Cases: the A-09 ``SendMessage`` request cases (A-04 inputs and
the ``differential/sides/aiogram3/request.py`` probes) plus the 05 §1 input (3×3 keyboard + 3
entities), which A-04 does not pin.

Approved differences (R26: a decision id and a narrow assertion each) are in ``APPROVED``, and
the nested one (an explicit ``None`` on a defaulted nested field) in its own test below.
"""

from __future__ import annotations

import json
import tomllib
import warnings
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

from aiogram import Bot, methods
from aiogram.client.default import Default, DefaultBotProperties
from aiogram.warnings import AiogramUnknownParameterWarning

encoder = pytest.importorskip("aiogram._core.encoder")
native = pytest.importorskip("aiogram._core.methods")

CORPUS = Path(__file__).parents[2] / "benchmarks" / "corpus" / "requests"
CHAT_ID = 100000001
KEYBOARD = {"inline_keyboard": [[{"text": "Так ✓", "callback_data": "yes"}]]}
KEYBOARD_3X3 = {
    "inline_keyboard": [
        [{"text": f"b{row}{col}", "callback_data": f"cb:{row}:{col}"} for col in range(3)]
        for row in range(3)
    ]
}
ENTITIES = [
    {"type": "bold", "offset": 0, "length": 5},
    {"type": "italic", "offset": 6, "length": 5},
    {"type": "text_link", "offset": 12, "length": 4, "url": "https://example.com"},
]


def build_json_body(bot: Bot, method: methods.TelegramMethod[Any]) -> str:
    """The tag's ``BaseSession._build_json_body`` (3x-09), unchanged but for ``self``."""
    session = bot.session
    files: dict[str, Any] = {}
    fields = []
    for key, value in method.model_dump(warnings=False, exclude_none=True).items():
        if isinstance(value, Default):
            value = bot.default[value.name]
        if isinstance(value, Enum):
            value = value.value
        prepared = session.prepare_value(value, bot=bot, files=files)
        if not prepared:
            continue
        if isinstance(value, str):  # the only form values that are not JSON already
            prepared = json.dumps(prepared)
        fields.append(f"{json.dumps(key)}:{prepared}")
    assert not files
    return "{" + ",".join(fields) + "}"


def corpus(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    spec = tomllib.loads((CORPUS / f"{name}.toml").read_text(encoding="utf-8"))
    return {**spec["params"], **spec.get("extra", {})}, spec.get("defaults", {})


CASES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    # A-04 inputs
    "request.sendMessage.plain": corpus("request.sendMessage.plain"),
    "request.sendMessage.defaults": corpus("request.sendMessage.defaults"),
    "request.raw-extra-kwargs": corpus("request.raw-extra-kwargs"),
    # A-09 probes
    "request.defaults.parse_mode": (
        {"chat_id": CHAT_ID, "text": "<b>hi</b> https://example.com"},
        {"parse_mode": "HTML"},
    ),
    "request.defaults.link_preview_protect": (
        {"chat_id": CHAT_ID, "text": "<b>hi</b> https://example.com"},
        {"link_preview_is_disabled": True, "protect_content": True},
    ),
    "request.hooks.none": ({"chat_id": CHAT_ID, "text": "hello", "reply_markup": KEYBOARD}, {}),
    "request.datetime.large_int": (
        {"chat_id": 2**53 + 1, "text": "hello", "message_thread_id": 2**31 + 7},
        {},
    ),
    "request.datetime.non_ascii": (
        {"chat_id": CHAT_ID, "text": "Привіт 👋 — “ok”   end", "reply_markup": KEYBOARD},
        {},
    ),
    # 05 §1: the 3×3 keyboard + 3 entities input (not pinned in A-04)
    "keyboard.3x3.entities.3": (
        {
            "chat_id": CHAT_ID,
            "text": "hello world link",
            "entities": ENTITIES,
            "reply_markup": KEYBOARD_3X3,
        },
        {"parse_mode": "HTML"},
    ),
    # nested bot defaults (3.x resolves `Default(...)` inside ReplyParameters / LinkPreviewOptions)
    "nested.defaults": (
        {
            "chat_id": "@channel",
            "text": "x",
            "reply_parameters": {"message_id": 1},
            "link_preview_options": {"url": "https://example.com"},
            "disable_notification": True,
        },
        {
            "parse_mode": "HTML",
            "allow_sending_without_reply": True,
            "link_preview_prefer_small_media": True,
        },
    ),
}

# key -> (decision, narrow assertion on (3.x body, native body))
APPROVED = {
    # 3.x still sends the deprecated param from `Default("link_preview_is_disabled")`; the 4.x
    # SendMessage has no such param (ledger reset)
    "disable_web_page_preview": (
        "11 §1",
        lambda three, four, defaults: (
            "disable_web_page_preview" not in four
            and three["disable_web_page_preview"] == defaults["link_preview_is_disabled"]
        ),
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_native_json_body_equals_the_3x09_body(case):
    kwargs, defaults = CASES[case]
    bot = Bot("42:DIFFERENTIAL", default=DefaultBotProperties(**defaults))
    three = json.loads(build_json_body(bot, methods.SendMessage(**kwargs)))
    with warnings.catch_warnings():
        # D99: once per (method, name) per process, so another test may have seen it first
        warnings.simplefilter("ignore", AiogramUnknownParameterWarning)
        method = native.SendMessage(**kwargs)
    body = encoder.encode(method, encoder.Defaults(DefaultBotProperties(**defaults)))
    assert isinstance(body, encoder.JsonBody)
    four = json.loads(body.data)
    for key in APPROVED.keys() & three.keys():
        decision, holds = APPROVED[key]
        assert holds(three, four, defaults), f"{key} ({decision})"
    assert four == {k: v for k, v in three.items() if k not in APPROVED}


@pytest.mark.parametrize(
    ("param", "value", "field", "prop"),
    [
        ("reply_parameters", {"message_id": 1}, "quote_parse_mode", {"parse_mode": "HTML"}),
        (
            "link_preview_options",
            {"url": "https://example.com"},
            "prefer_small_media",
            {"link_preview_prefer_small_media": True},
        ),
    ],
)
def test_approved_explicit_none_on_a_nested_default(param, value, field, prop):
    """Approved difference: an explicit ``None`` on a nested defaulted field gets the bot default.

    Decision: the native side treats it as absent, because a B-06 view stores an explicit
    ``None`` as unset, so the two cannot be told apart; 3.x drops the field instead.
    """
    kwargs = {"chat_id": CHAT_ID, "text": "x", param: {**value, field: None}}
    bot = Bot("42:DIFFERENTIAL", default=DefaultBotProperties(**prop))
    three = json.loads(build_json_body(bot, methods.SendMessage(**kwargs)))
    body = encoder.encode(
        native.SendMessage(**kwargs), encoder.Defaults(DefaultBotProperties(**prop))
    )
    four = json.loads(body.data)
    assert field not in three[param]
    assert four[param] == {**three[param], field: next(iter(prop.values()))}

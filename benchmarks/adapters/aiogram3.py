"""aiogram 3.x adapter: corpus inputs in, aiogram objects and calls out.

Every function a case uses lives here. Keep it thin: build what the input describes with public
3.x API, nothing the measured code paths would not do themselves.
"""

from __future__ import annotations

import copy
import json
import os
import pickle
import types
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web
from benchmarks.b_gate import dispatch as b12

import aiogram
from aiogram import Bot, Dispatcher, F, Router, methods
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    MessageEntity,
    Update,
    User,
)
from aiogram.utils.formatting import Text
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.utils.serialization import deserialize_telegram_object
from aiogram.utils.text_decorations import html_decoration

TOKEN = "42:TEST-TOKEN-FOR-BENCHMARKS-0000000000"  # fabricated, matches no real bot


def method_class(name: str) -> type[methods.TelegramMethod[Any]]:
    return getattr(methods, name[0].upper() + name[1:])


# -- decode -----------------------------------------------------------------------------------


def decode_update(raw: bytes) -> Update:
    update = Update.model_validate_json(raw)
    update.event_type  # noqa: B018  the type lookup is part of the decode path
    return update


def response_decoder(method: str, status: int) -> Callable[[str], Any]:
    """The polling/response path: ``BaseSession.check_response`` with envelope + result types."""
    bot = Bot(TOKEN)
    instance = method_class(method).model_construct()
    check = bot.session.check_response
    return lambda content: check(bot, instance, status, content)


def retained_child(response: Any) -> Any:
    """One child kept from a decoded getUpdates batch (R04: does it pin the whole batch?)."""
    return response.result[0].message.chat


# -- dispatch ---------------------------------------------------------------------------------


def _patched(payload: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    payload = copy.deepcopy(payload)
    for dotted, value in patch.items():
        *path, last = dotted.split(".")
        node = payload
        for key in path:
            node = node[key]
        node[last] = value
    return payload


# BENCH_SYNC_TEXT_EQ=thread also moves the dispatcher to SyncFilterMode.THREAD (4.x only)
_SYNC_KWARGS: dict[str, Any] = (
    {"sync_filters": "thread"} if os.environ.get("BENCH_SYNC_TEXT_EQ") == "thread" else {}
)


# BENCH_EXTRA_SYNC=N puts N always-true sync filters before each handler's own filters: the slope
# of the case time over N is the cost of one sync filter (E-07)
_EXTRA_SYNC = [lambda message: True for _ in range(int(os.environ.get("BENCH_EXTRA_SYNC", "0")))]


def _filter(spec: dict[str, Any]) -> Any:
    if spec["kind"] == "command":
        return Command(*spec["commands"])
    if spec["kind"] == "text_eq":
        if os.environ.get("BENCH_SYNC_TEXT_EQ"):
            # E-07: the same test as a sync lambda, to measure what one sync filter costs
            value = spec["value"]
            return lambda message: message.text == value
        return F.text == spec["value"]
    msg = f"unknown filter kind {spec['kind']!r}"
    raise ValueError(msg)


async def _pass(handler: Any, event: Any, data: dict[str, Any]) -> Any:
    return await handler(event, data)


def _handler(handler_id: str) -> Callable[..., Awaitable[str]]:
    async def handler(event: Any) -> str:
        return handler_id

    return handler


def build_dispatch(
    topology: dict[str, Any], updates: dict[str, Any], fsm: bool, middleware: Any = _pass
) -> tuple[Callable[[], Awaitable[None]], Callable[[], Awaitable[None]]]:
    """A dispatcher for a ``routing/*.toml`` topology.

    Returns ``(feed_all, verify)``: ``feed_all`` feeds every ``[[event]]`` once, ``verify``
    checks each lands on its ``expect`` handler. ``updates`` maps wire ids to payloads.
    ``middleware`` is what a ``pass`` middleware registers (the 4.x adapter passes its own).
    """
    bot = Bot(TOKEN)
    routers: dict[str, Router] = {}
    for spec in topology["router"]:
        if "parent" not in spec:
            router: Router = Dispatcher(
                storage=MemoryStorage(), disable_fsm=not fsm, **_SYNC_KWARGS
            )
        else:
            router = Router(name=spec["name"])
            routers[spec["parent"]].include_router(router)
        routers[spec["name"]] = router
        for mw in spec.get("outer_middlewares", []):
            router.observers[mw["event"]].outer_middleware(middleware)
        for mw in spec.get("inner_middlewares", []):
            router.observers[mw["event"]].middleware(middleware)
        for handler in spec.get("handler", []):
            router.observers[handler["event"]].register(
                _handler(handler["id"]), *_EXTRA_SYNC, *map(_filter, handler.get("filters", []))
            )
    dp = next(iter(routers.values()))
    assert isinstance(dp, Dispatcher)

    events = [
        (
            Update.model_validate(
                _patched(updates[event["update"]], event.get("patch", {})), context={"bot": bot}
            ),
            event["expect"],
        )
        for event in topology["event"]
    ]
    feed = dp.feed_update

    async def feed_all() -> None:
        for update, _ in events:
            await feed(bot, update)

    async def verify() -> None:
        for update, expect in events:
            result = await feed(bot, update)
            got = "unhandled" if result is UNHANDLED else result
            assert got == expect, f"update {update.update_id}: expected {expect}, got {got}"

    return feed_all, verify


# -- requests ---------------------------------------------------------------------------------


def _value(value: Any, files: Callable[[str], bytes]) -> Any:
    if isinstance(value, dict):
        if set(value) == {"corpus_file"}:
            return BufferedInputFile(files(value["corpus_file"]), filename=value["corpus_file"])
        return {k: _value(v, files) for k, v in value.items()}
    if isinstance(value, list):
        return [_value(v, files) for v in value]
    return value


def build_method(request: dict[str, Any], files: Callable[[str], bytes]) -> Any:
    params = _value(request.get("params", {}), files)
    return method_class(request["method"])(**params, **request.get("extra", {}))


async def fake_api(responses: dict[str, bytes]) -> tuple[str, Callable[[], Awaitable[None]]]:
    """A local Bot API on 127.0.0.1 answering each method with a pinned envelope.

    Returns ``(base_url, close)``. The body is read in full, as a real server would.
    """

    async def answer(request: web.Request) -> web.Response:
        await request.read()
        return web.Response(
            body=responses[request.match_info["method"]], content_type="application/json"
        )

    app = web.Application()
    app.router.add_post("/bot{token}/{method}", answer)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    return f"http://127.0.0.1:{port}", runner.cleanup


def list_envelope(single: bytes) -> bytes:
    """``{"ok": true, "result": X}`` -> ``{"ok": true, "result": [X]}`` (sendMediaGroup)."""
    envelope = json.loads(single)
    envelope["result"] = [envelope["result"]]
    return json.dumps(envelope).encode()


def api_bot(base_url: str, defaults: dict[str, Any]) -> Bot:
    session = AiohttpSession(api=TelegramAPIServer.from_base(base_url))
    return Bot(TOKEN, session=session, default=DefaultBotProperties(**defaults))


# -- utilities --------------------------------------------------------------------------------


def keyboard_buttons(markup: dict[str, Any]) -> tuple[list[InlineKeyboardButton], int]:
    rows = markup["inline_keyboard"]
    return [InlineKeyboardButton(**b) for row in rows for b in row], len(rows[0])


def build_keyboard(buttons: list[InlineKeyboardButton], width: int) -> Any:
    builder = InlineKeyboardBuilder()
    for button in buttons:
        builder.add(button)
    builder.adjust(width)
    return builder.as_markup()


def keyboard_dump(markup: Any) -> Any:
    return markup.model_dump(mode="json", exclude_none=True)


def entities(payload: dict[str, Any]) -> tuple[str, list[MessageEntity]]:
    return payload["text"], [MessageEntity(**e) for e in payload["entities"]]


def formatting_html(text: str, items: list[MessageEntity]) -> str:
    return Text.from_entities(text, items).as_html()


def unparse_html(text: str, items: list[MessageEntity]) -> str:
    return html_decoration.unparse(text, items)


_PY_TYPES = {"int": int, "str": str, "bool": bool, "float": float}


def callback_filters(spec: dict[str, Any]) -> list[Any]:
    filters = []
    for cls in spec["classes"]:
        annotations = {f["name"]: _PY_TYPES[f["type"]] for f in cls["fields"]}
        data_cls = types.new_class(
            f"CB_{cls['prefix']}",
            (CallbackData,),
            {"prefix": cls["prefix"], "sep": spec["separator"]},
            lambda ns, a=annotations: ns.update(__annotations__=a, __module__=__name__),
        )
        filters.append(data_cls.filter())
    return filters


def callback_query(data: str) -> CallbackQuery:
    user = User(id=100000001, is_bot=False, first_name="Alice")
    return CallbackQuery(id="1", from_user=user, chat_instance="1", data=data)


def deserialize(method: Any, defaults: dict[str, Any]) -> Any:
    return deserialize_telegram_object(method, default=DefaultBotProperties(**defaults))


def memory_storage() -> tuple[Any, Any]:
    return MemoryStorage(), StorageKey(bot_id=42, chat_id=100000001, user_id=100000001)


def event_isolation() -> tuple[Any, Any]:
    return SimpleEventIsolation(), StorageKey(bot_id=42, chat_id=100000001, user_id=100000001)


# -- B gate hooks (B-02) ------------------------------------------------------------------------
# The 3.x side of every benchmarks/b_gate/gate.toml workload. aiogram4.GATE holds the native
# ones under the same names; benchmarks/cases/gate.py says which workload calls which.


class _SubUpdate(Update):
    """A user subclass (``subclass.instantiate``): 3.x decodes into it with model_validate_json."""


_GATE_BOT: Bot | None = None


def _gate_bot() -> Bot:
    global _GATE_BOT  # noqa: PLW0603  one bot per worker, made on first use
    if _GATE_BOT is None:
        _GATE_BOT = Bot(TOKEN)
    return _GATE_BOT


def _decode_bound(raw: bytes) -> Update:
    return Update.model_validate_json(raw, context={"bot": _gate_bot()})


def _encoder(defaults: dict[str, Any]) -> Callable[[Any], bytes]:
    """The request body ``make_request`` sends: the tag's 3x-09 JSON, encoded, by a bot with the
    request fixture's ``[defaults]`` (they fill parse_mode, link preview, protect_content)."""
    bot = Bot(TOKEN, default=DefaultBotProperties(**defaults))
    build = bot.session._build_json_body  # type: ignore[attr-defined]  # noqa: SLF001

    def encode(method: Any) -> bytes:
        return build(bot=bot, method=method).encode()  # type: ignore[no-any-return]

    return encode


def _text_eq_resolver(value: str) -> Callable[[Any], Any]:
    return (F.message.text == value).resolve


def _not_applicable(*args: Any) -> Any:
    raise AssertionError("native-only workload")  # never called: the case reports n/a first


NOT_APPLICABLE: Callable[..., Any] = _not_applicable


def _dispatch(
    topology: dict[str, Any],
    updates: dict[str, Any],
    *,
    fsm: bool,
    position: str | None,
    routing_keys: bool,
) -> Any:
    """B-12: the installed aiogram's dispatcher (the tag's, as ``compare``'s base) on pydantic
    updates. ``routing_keys`` is the native side's extra work only."""
    return b12.prepare(
        aiogram,
        topology,
        updates,
        fsm=fsm,
        position=position,
        decode=lambda raw, bot: Update.model_validate_json(raw, context={"bot": bot}),
    )


GATE: dict[str, Callable[..., Any]] = {
    "decode_update": decode_update,
    "response_decoder": response_decoder,
    # 3.x objects are fully materialised on decode: nothing left to read
    "materialise": lambda update: update,
    # 3.x has no `.raw`: the nearest is the dict dump, kept next to the update
    "raw_and_dict": lambda update: (update, update.model_dump()),
    "to_json": lambda update: update.model_dump_json(),
    "to_dict": lambda update: update.model_dump(),
    "pickle_round_trip": lambda update: pickle.loads(pickle.dumps(update)),  # noqa: S301
    # keyword construction from a wire-shaped tree (B-06; no gate.toml workload yet)
    "construct": lambda data: Update(**data),
    "decode_bound": _decode_bound,
    "subclass_decoder": lambda: _SubUpdate.model_validate_json,
    "text_eq_resolver": _text_eq_resolver,
    "build_method": build_method,
    "remount": NOT_APPLICABLE,
    "dispatch": _dispatch,
}
# the tag's 3x-09 JSON body; an older 3.x has none, so encode is `missing` there
GATE.update({"encoder": _encoder} if hasattr(AiohttpSession, "_build_json_body") else {})

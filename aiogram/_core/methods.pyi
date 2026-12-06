# Hand-written stub of the native submodule `aiogram._core.methods`
# (crates/aiogram-core/src/methods; the classes are in crates/aiogram-core/src/generated/methods),
# checked against the built module by `make stubtest` (PD-36): the B spike's Bot API methods,
# not wired into `aiogram.methods` (PD-03), whose name they carry in `__module__`.
#
# Constructors are keyword-only (D100). An unknown keyword is forwarded to Telegram when it is
# JSON-shaped and warns once per (method, name) with `AiogramUnknownParameterWarning` (D99); the
# stubs list no `**extra` (PD-23), so a type checker reports one.
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, ClassVar, final

from aiogram.client.default import Default

from .views import InlineKeyboardMarkup, LinkPreviewOptions, MessageEntity, ReplyParameters

__all__ = ["SendMessage", "_ValueProbe"]

@final
class SendMessage:
    """``sendMessage``; parameters outside the spike set take wire-shaped values (D97)."""

    __api_method__: ClassVar[str]
    def __new__(
        cls,
        *,
        chat_id: int | str | None = None,
        text: str | Any,
        business_connection_id: str | None = None,
        message_thread_id: int | None = None,
        direct_messages_topic_id: int | None = None,
        parse_mode: str | Default | None = ...,
        entities: Sequence[MessageEntity | dict[str, Any]] | None = None,
        link_preview_options: LinkPreviewOptions | dict[str, Any] | Default | None = ...,
        disable_notification: bool | None = None,
        protect_content: bool | Default | None = ...,
        allow_paid_broadcast: bool | None = None,
        message_effect_id: str | None = None,
        suggested_post_parameters: Any = None,
        reply_parameters: ReplyParameters | dict[str, Any] | None = None,
        reply_markup: InlineKeyboardMarkup | Any = None,
        ephemeral_message_parameters: Any = None,
    ) -> SendMessage: ...
    @property
    def chat_id(self) -> int | str | None: ...
    @property
    def text(self) -> str | Any:
        """A ``str``, or a lazy text rendered at encode time (``__aiogram_render__``, D117)."""
    @property
    def business_connection_id(self) -> str | None: ...
    @property
    def message_thread_id(self) -> int | None: ...
    @property
    def direct_messages_topic_id(self) -> int | None: ...
    @property
    def parse_mode(self) -> str | Default | None: ...
    @property
    def entities(self) -> tuple[MessageEntity, ...] | None: ...
    @property
    def link_preview_options(self) -> LinkPreviewOptions | Default | None: ...
    @property
    def disable_notification(self) -> bool | None: ...
    @property
    def protect_content(self) -> bool | Default | None: ...
    @property
    def allow_paid_broadcast(self) -> bool | None: ...
    @property
    def message_effect_id(self) -> str | None: ...
    @property
    def suggested_post_parameters(self) -> Any: ...
    @property
    def reply_parameters(self) -> ReplyParameters | None: ...
    @property
    def reply_markup(self) -> InlineKeyboardMarkup | Any: ...
    @property
    def ephemeral_message_parameters(self) -> Any: ...

@final
class _ValueProbe:
    """Test-only method (the DateTime rules of the shared value writer); never sent."""

    __api_method__: ClassVar[str]
    def __new__(
        cls, *, until_date: int | float | datetime | timedelta | None = None, value: Any = None
    ) -> _ValueProbe: ...
    @property
    def until_date(self) -> int | float | datetime | timedelta | None: ...
    @property
    def value(self) -> Any: ...

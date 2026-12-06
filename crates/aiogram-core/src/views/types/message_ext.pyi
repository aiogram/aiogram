# Stub fragment of message_ext.rs (D11, B-10). The class body is copied verbatim to the end of
# `class Message` in aiogram/_core/views.pyi (tests/test_core/test_views_ext.py checks it); C-14
# merges fragments into the generated stubs.
class Message:
    @property
    def html_text(self) -> str:
        """The text (else the caption) with its entities as Telegram HTML, as 3.x
        ``html_decoration`` renders it; ``ValueError`` for a malformed entity."""
    def answer(
        self,
        *,
        text: str | Any,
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
    ) -> Any:
        """``bot(SendMessage(...))`` to this chat: what the bot's ``__call__`` returns (a
        coroutine), with ``chat_id``, ``message_thread_id``, ``business_connection_id`` and
        ``direct_messages_topic_id`` filled from the message."""

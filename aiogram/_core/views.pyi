# Hand-written stub of the native submodule `aiogram._core.views` (crates/aiogram-core/src/views),
# checked against the built module by `make stubtest` (PD-36). The B spike's view classes: not
# wired into `aiogram.types` (PD-03), whose name they carry in `__module__`.
#
# Fields outside the spike set (and `Unknown…` union members, C-19) raise `NotImplementedError`.
# Constructors (B-06) are keyword-only; unknown keywords are extras, which must be JSON-shaped
# (D87). On a field with a bot default (`... | Default | None`), `None` is an explicit null that
# cancels the default and `Default(...)` (the default) leaves the field unset.
from collections.abc import Sequence
from datetime import datetime
from typing import Any, NoReturn, Self, final

from typing_extensions import disjoint_base

from aiogram.client.default import Default

from .decode import UpdateDecodeError

__all__ = [
    "CallbackQuery",
    "Chat",
    "InaccessibleMessage",
    "InlineKeyboardButton",
    "InlineKeyboardMarkup",
    "LinkPreviewOptions",
    "MaybeInaccessibleMessage",
    "Message",
    "MessageEntity",
    "MessageOrigin",
    "MessageOriginChannel",
    "MessageOriginChat",
    "MessageOriginHiddenUser",
    "MessageOriginUser",
    "PhotoSize",
    "ReplyParameters",
    "RoutingKeys",
    "TelegramObject",
    "TextQuote",
    "Update",
    "User",
    "_load",
]

class TelegramObject:
    """The shared value surface of every type (B-06, D91–D95, D108)."""

    def to_json(self) -> bytes:
        """Wire JSON: wire names, unix ints, canonical key order, no ``null`` (D93) but the
        explicit one of a field with a bot default."""
    def to_dict(self) -> dict[str, Any]:
        """The wire shape as builtins, a fresh ``dict`` (D93)."""
    @classmethod
    def from_json(cls, data: bytes | str, *, bot: Any = None) -> Self:
        """Decodes wire JSON; the object keeps these bytes as ``raw_json`` (D108)."""
    @classmethod
    def from_dict(cls, data: dict[str, Any], *, bot: Any = None) -> Self:
        """Validates a wire-shaped ``dict`` (``from`` or ``from_user``)."""
    def replace(self, **changes: Any) -> Self:
        """A validated copy with ``changes``; same bot (D108). ``None`` unsets a field, except on
        a field with a bot default, where it is an explicit null (``Default(...)`` unsets)."""
    @property
    def bot(self) -> Any:
        """The bot this view is bound to, else ``None``; its children carry the same one."""
    def as_(self, bot: Any) -> Self:
        """A view of the same data bound to ``bot`` (``None``: unbound), with its own cache
        (D103). The object itself when ``bot`` is already its bot."""
    def __replace__(self, **changes: Any) -> Self: ...
    def __copy__(self) -> Self:
        """Values are immutable: a copy is the object itself, bot included. A subclass instance
        with state (``__getstate__()``) is copied into a new object with the same data and bot."""
    def __deepcopy__(self, memo: Any, /) -> Self: ...
    def __eq__(self, other: object, /) -> bool:
        """Same class and equal data; the bot binding is ignored (D108)."""
    def __hash__(self) -> int:
        """``TypeError`` when an extra holds a list or an object (D108)."""
    def __reduce__(self) -> tuple[Any, ...]:
        """``(_load, (name, raw_json))``; a subclass adds its class and ``__getstate__()``."""

def _load(name: str, data: bytes, cls: type[TelegramObject] | None = None) -> TelegramObject:
    """The pickle loader (``__reduce__``): ``name``'s ``from_json`` (unbound), as ``cls`` (a
    subclass of ``name``'s class) when given; the subclass's ``__init__`` does not run."""

class MaybeInaccessibleMessage(TelegramObject):
    """The base of ``Message`` and ``InaccessibleMessage`` (D83); abstract."""

class MessageOrigin(TelegramObject):
    """The base of the four ``MessageOrigin*`` types (D83); abstract."""

@disjoint_base
class Update(TelegramObject):
    def __new__(
        cls,
        *,
        update_id: int,
        message: Message | dict[str, Any] | None = None,
        edited_message: Message | dict[str, Any] | None = None,
        channel_post: Message | dict[str, Any] | None = None,
        edited_channel_post: Any | None = None,
        business_connection: Any | None = None,
        business_message: Any | None = None,
        edited_business_message: Any | None = None,
        deleted_business_messages: Any | None = None,
        guest_message: Any | None = None,
        message_reaction: Any | None = None,
        message_reaction_count: Any | None = None,
        inline_query: Any | None = None,
        chosen_inline_result: Any | None = None,
        callback_query: CallbackQuery | dict[str, Any] | None = None,
        shipping_query: Any | None = None,
        pre_checkout_query: Any | None = None,
        purchased_paid_media: Any | None = None,
        poll: Any | None = None,
        poll_answer: Any | None = None,
        my_chat_member: Any | None = None,
        chat_member: Any | None = None,
        chat_join_request: Any | None = None,
        chat_boost: Any | None = None,
        removed_chat_boost: Any | None = None,
        managed_bot: Any | None = None,
        subscription: Any | None = None,
        stopped_message_generation: Any | None = None,
        widget_query: Any | None = None,
        shared_widget_query: Any | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The received update as a fresh ``dict`` (D108); ``ValueError`` if it is not JSON."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def update_id(self) -> int | None: ...
    @property
    def decode_error(self) -> UpdateDecodeError | None: ...
    @property
    def message(self) -> Message | None: ...
    @property
    def edited_message(self) -> Message | None: ...
    @property
    def channel_post(self) -> Message | None: ...
    @property
    def callback_query(self) -> CallbackQuery | None: ...
    @property
    def edited_channel_post(self) -> NoReturn: ...
    @property
    def business_connection(self) -> NoReturn: ...
    @property
    def business_message(self) -> NoReturn: ...
    @property
    def edited_business_message(self) -> NoReturn: ...
    @property
    def deleted_business_messages(self) -> NoReturn: ...
    @property
    def guest_message(self) -> NoReturn: ...
    @property
    def message_reaction(self) -> NoReturn: ...
    @property
    def message_reaction_count(self) -> NoReturn: ...
    @property
    def inline_query(self) -> NoReturn: ...
    @property
    def chosen_inline_result(self) -> NoReturn: ...
    @property
    def shipping_query(self) -> NoReturn: ...
    @property
    def pre_checkout_query(self) -> NoReturn: ...
    @property
    def purchased_paid_media(self) -> NoReturn: ...
    @property
    def poll(self) -> NoReturn: ...
    @property
    def poll_answer(self) -> NoReturn: ...
    @property
    def my_chat_member(self) -> NoReturn: ...
    @property
    def chat_member(self) -> NoReturn: ...
    @property
    def chat_join_request(self) -> NoReturn: ...
    @property
    def chat_boost(self) -> NoReturn: ...
    @property
    def removed_chat_boost(self) -> NoReturn: ...
    @property
    def managed_bot(self) -> NoReturn: ...
    @property
    def subscription(self) -> NoReturn: ...
    @property
    def stopped_message_generation(self) -> NoReturn: ...
    @property
    def widget_query(self) -> NoReturn: ...
    @property
    def shared_widget_query(self) -> NoReturn: ...
    def routing_keys(self) -> RoutingKeys:
        """The routing keys of this update, built once per view (13 B14)."""

@disjoint_base
class CallbackQuery(TelegramObject):
    def __new__(
        cls,
        *,
        id: str,
        from_user: User | dict[str, Any],
        chat_instance: str,
        message: Message | InaccessibleMessage | dict[str, Any] | None = None,
        inline_message_id: str | None = None,
        data: str | None = None,
        game_short_name: str | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def id(self) -> str: ...
    @property
    def from_user(self) -> User: ...
    @property
    def chat_instance(self) -> str: ...
    @property
    def message(self) -> Message | InaccessibleMessage | None: ...
    @property
    def inline_message_id(self) -> str | None: ...
    @property
    def data(self) -> str | None: ...
    @property
    def game_short_name(self) -> str | None: ...

@disjoint_base
class Chat(TelegramObject):
    def __new__(
        cls,
        *,
        id: int,
        type: str,
        title: str | None = None,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        is_forum: bool | None = None,
        is_direct_messages: bool | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def id(self) -> int: ...
    @property
    def type(self) -> str: ...
    @property
    def title(self) -> str | None: ...
    @property
    def username(self) -> str | None: ...
    @property
    def first_name(self) -> str | None: ...
    @property
    def last_name(self) -> str | None: ...
    @property
    def is_forum(self) -> bool | None: ...
    @property
    def is_direct_messages(self) -> bool | None: ...

@disjoint_base
class InaccessibleMessage(MaybeInaccessibleMessage):
    def __new__(
        cls, *, chat: Chat | dict[str, Any], message_id: int, date: int = 0, **extras: Any
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def chat(self) -> Chat: ...
    @property
    def message_id(self) -> int: ...
    @property
    def date(self) -> int: ...

@disjoint_base
class InlineKeyboardMarkup(TelegramObject):
    def __new__(
        cls,
        *,
        inline_keyboard: Sequence[Sequence[InlineKeyboardButton | dict[str, Any]]],
        force_reply: bool | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def inline_keyboard(self) -> tuple[tuple[InlineKeyboardButton, ...], ...]: ...
    @property
    def force_reply(self) -> bool | None: ...

@disjoint_base
class InlineKeyboardButton(TelegramObject):
    def __new__(
        cls,
        *,
        text: str,
        icon_custom_emoji_id: str | None = None,
        style: str | None = None,
        url: str | None = None,
        callback_data: str | None = None,
        web_app: Any | None = None,
        login_url: Any | None = None,
        switch_inline_query: str | None = None,
        switch_inline_query_current_chat: str | None = None,
        switch_inline_query_chosen_chat: Any | None = None,
        copy_text: Any | None = None,
        callback_game: Any | None = None,
        pay: bool | None = None,
        disabled: Any | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def text(self) -> str: ...
    @property
    def icon_custom_emoji_id(self) -> str | None: ...
    @property
    def style(self) -> str | None: ...
    @property
    def url(self) -> str | None: ...
    @property
    def callback_data(self) -> str | None: ...
    @property
    def web_app(self) -> NoReturn: ...
    @property
    def login_url(self) -> NoReturn: ...
    @property
    def switch_inline_query(self) -> str | None: ...
    @property
    def switch_inline_query_current_chat(self) -> str | None: ...
    @property
    def switch_inline_query_chosen_chat(self) -> NoReturn: ...
    @property
    def copy_text(self) -> NoReturn: ...
    @property
    def callback_game(self) -> NoReturn: ...
    @property
    def pay(self) -> bool | None: ...
    @property
    def disabled(self) -> NoReturn: ...

@disjoint_base
class LinkPreviewOptions(TelegramObject):
    def __new__(
        cls,
        *,
        is_disabled: bool | Default | None = ...,
        url: str | None = None,
        prefer_small_media: bool | Default | None = ...,
        prefer_large_media: bool | Default | None = ...,
        show_above_text: bool | Default | None = ...,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def is_disabled(self) -> bool | None: ...
    @property
    def url(self) -> str | None: ...
    @property
    def prefer_small_media(self) -> bool | None: ...
    @property
    def prefer_large_media(self) -> bool | None: ...
    @property
    def show_above_text(self) -> bool | None: ...

@disjoint_base
class Message(MaybeInaccessibleMessage):
    def __new__(
        cls,
        *,
        message_id: int,
        date: datetime | int | float,
        chat: Chat | dict[str, Any],
        message_thread_id: int | None = None,
        direct_messages_topic: Any | None = None,
        from_user: User | dict[str, Any] | None = None,
        sender_chat: Chat | dict[str, Any] | None = None,
        sender_boost_count: int | None = None,
        sender_business_bot: User | dict[str, Any] | None = None,
        sender_tag: str | None = None,
        guest_query_id: str | None = None,
        business_connection_id: str | None = None,
        forward_origin: Any | None = None,
        is_topic_message: bool | None = None,
        is_automatic_forward: bool | None = None,
        reply_to_message: Message | dict[str, Any] | None = None,
        external_reply: Any | None = None,
        quote: TextQuote | dict[str, Any] | None = None,
        reply_to_story: Any | None = None,
        reply_to_checklist_task_id: int | None = None,
        reply_to_poll_option_id: str | None = None,
        via_bot: User | dict[str, Any] | None = None,
        guest_bot_caller_user: User | dict[str, Any] | None = None,
        guest_bot_caller_chat: Chat | dict[str, Any] | None = None,
        edit_date: int | None = None,
        has_protected_content: bool | None = None,
        is_from_offline: bool | None = None,
        is_paid_post: bool | None = None,
        media_group_id: str | None = None,
        author_signature: str | None = None,
        paid_star_count: int | None = None,
        text: str | None = None,
        entities: Sequence[MessageEntity | dict[str, Any]] | None = None,
        link_preview_options: LinkPreviewOptions | dict[str, Any] | None = None,
        suggested_post_info: Any | None = None,
        effect_id: str | None = None,
        animation: Any | None = None,
        audio: Any | None = None,
        document: Any | None = None,
        live_photo: Any | None = None,
        paid_media: Any | None = None,
        photo: Sequence[PhotoSize | dict[str, Any]] | None = None,
        sticker: Any | None = None,
        story: Any | None = None,
        video: Any | None = None,
        video_note: Any | None = None,
        voice: Any | None = None,
        caption: str | None = None,
        caption_entities: Sequence[MessageEntity | dict[str, Any]] | None = None,
        show_caption_above_media: bool | None = None,
        has_media_spoiler: bool | None = None,
        checklist: Any | None = None,
        contact: Any | None = None,
        dice: Any | None = None,
        game: Any | None = None,
        poll: Any | None = None,
        venue: Any | None = None,
        location: Any | None = None,
        new_chat_members: Sequence[User | dict[str, Any]] | None = None,
        left_chat_member: User | dict[str, Any] | None = None,
        chat_owner_left: Any | None = None,
        chat_owner_changed: Any | None = None,
        new_chat_title: str | None = None,
        new_chat_photo: Sequence[PhotoSize | dict[str, Any]] | None = None,
        delete_chat_photo: bool | None = None,
        group_chat_created: bool | None = None,
        supergroup_chat_created: bool | None = None,
        channel_chat_created: bool | None = None,
        message_auto_delete_timer_changed: Any | None = None,
        migrate_to_chat_id: int | None = None,
        migrate_from_chat_id: int | None = None,
        pinned_message: Message | InaccessibleMessage | dict[str, Any] | None = None,
        invoice: Any | None = None,
        successful_payment: Any | None = None,
        refunded_payment: Any | None = None,
        users_shared: Any | None = None,
        chat_shared: Any | None = None,
        gift: Any | None = None,
        unique_gift: Any | None = None,
        gift_upgrade_sent: Any | None = None,
        connected_website: str | None = None,
        write_access_allowed: Any | None = None,
        passport_data: Any | None = None,
        proximity_alert_triggered: Any | None = None,
        boost_added: Any | None = None,
        chat_background_set: Any | None = None,
        checklist_tasks_done: Any | None = None,
        checklist_tasks_added: Any | None = None,
        direct_message_price_changed: Any | None = None,
        forum_topic_created: Any | None = None,
        forum_topic_edited: Any | None = None,
        forum_topic_closed: Any | None = None,
        forum_topic_reopened: Any | None = None,
        general_forum_topic_hidden: Any | None = None,
        general_forum_topic_unhidden: Any | None = None,
        giveaway_created: Any | None = None,
        giveaway: Any | None = None,
        giveaway_winners: Any | None = None,
        giveaway_completed: Any | None = None,
        managed_bot_created: Any | None = None,
        paid_message_price_changed: Any | None = None,
        poll_option_added: Any | None = None,
        poll_option_deleted: Any | None = None,
        suggested_post_approved: Any | None = None,
        suggested_post_approval_failed: Any | None = None,
        suggested_post_declined: Any | None = None,
        suggested_post_paid: Any | None = None,
        suggested_post_refunded: Any | None = None,
        video_chat_scheduled: Any | None = None,
        video_chat_started: Any | None = None,
        video_chat_ended: Any | None = None,
        video_chat_participants_invited: Any | None = None,
        web_app_data: Any | None = None,
        reply_markup: InlineKeyboardMarkup | dict[str, Any] | None = None,
        rich_message: Any | None = None,
        receiver_user: User | dict[str, Any] | None = None,
        ephemeral_message_id: int | None = None,
        community_chat_added: Any | None = None,
        community_chat_removed: Any | None = None,
        community_chat_joined: Any | None = None,
        widget: Any | None = None,
        paid_messages_waived: Any | None = None,
        ton_wallet_transfer: Any | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def message_id(self) -> int: ...
    @property
    def date(self) -> datetime: ...
    @property
    def chat(self) -> Chat: ...
    @property
    def message_thread_id(self) -> int | None: ...
    @property
    def direct_messages_topic(self) -> NoReturn: ...
    @property
    def from_user(self) -> User | None: ...
    @property
    def sender_chat(self) -> Chat | None: ...
    @property
    def sender_boost_count(self) -> int | None: ...
    @property
    def sender_business_bot(self) -> User | None: ...
    @property
    def sender_tag(self) -> str | None: ...
    @property
    def guest_query_id(self) -> str | None: ...
    @property
    def business_connection_id(self) -> str | None: ...
    @property
    def forward_origin(
        self,
    ) -> (
        MessageOriginUser
        | MessageOriginHiddenUser
        | MessageOriginChat
        | MessageOriginChannel
        | None
    ): ...
    @property
    def is_topic_message(self) -> bool | None: ...
    @property
    def is_automatic_forward(self) -> bool | None: ...
    @property
    def reply_to_message(self) -> Message | None: ...
    @property
    def external_reply(self) -> NoReturn: ...
    @property
    def quote(self) -> TextQuote | None: ...
    @property
    def reply_to_story(self) -> NoReturn: ...
    @property
    def reply_to_checklist_task_id(self) -> int | None: ...
    @property
    def reply_to_poll_option_id(self) -> str | None: ...
    @property
    def via_bot(self) -> User | None: ...
    @property
    def guest_bot_caller_user(self) -> User | None: ...
    @property
    def guest_bot_caller_chat(self) -> Chat | None: ...
    @property
    def edit_date(self) -> int | None: ...
    @property
    def has_protected_content(self) -> bool | None: ...
    @property
    def is_from_offline(self) -> bool | None: ...
    @property
    def is_paid_post(self) -> bool | None: ...
    @property
    def media_group_id(self) -> str | None: ...
    @property
    def author_signature(self) -> str | None: ...
    @property
    def paid_star_count(self) -> int | None: ...
    @property
    def text(self) -> str | None: ...
    @property
    def entities(self) -> tuple[MessageEntity, ...] | None: ...
    @property
    def link_preview_options(self) -> LinkPreviewOptions | None: ...
    @property
    def suggested_post_info(self) -> NoReturn: ...
    @property
    def effect_id(self) -> str | None: ...
    @property
    def animation(self) -> NoReturn: ...
    @property
    def audio(self) -> NoReturn: ...
    @property
    def document(self) -> NoReturn: ...
    @property
    def live_photo(self) -> NoReturn: ...
    @property
    def paid_media(self) -> NoReturn: ...
    @property
    def photo(self) -> tuple[PhotoSize, ...] | None: ...
    @property
    def sticker(self) -> NoReturn: ...
    @property
    def story(self) -> NoReturn: ...
    @property
    def video(self) -> NoReturn: ...
    @property
    def video_note(self) -> NoReturn: ...
    @property
    def voice(self) -> NoReturn: ...
    @property
    def caption(self) -> str | None: ...
    @property
    def caption_entities(self) -> tuple[MessageEntity, ...] | None: ...
    @property
    def show_caption_above_media(self) -> bool | None: ...
    @property
    def has_media_spoiler(self) -> bool | None: ...
    @property
    def checklist(self) -> NoReturn: ...
    @property
    def contact(self) -> NoReturn: ...
    @property
    def dice(self) -> NoReturn: ...
    @property
    def game(self) -> NoReturn: ...
    @property
    def poll(self) -> NoReturn: ...
    @property
    def venue(self) -> NoReturn: ...
    @property
    def location(self) -> NoReturn: ...
    @property
    def new_chat_members(self) -> tuple[User, ...] | None: ...
    @property
    def left_chat_member(self) -> User | None: ...
    @property
    def chat_owner_left(self) -> NoReturn: ...
    @property
    def chat_owner_changed(self) -> NoReturn: ...
    @property
    def new_chat_title(self) -> str | None: ...
    @property
    def new_chat_photo(self) -> tuple[PhotoSize, ...] | None: ...
    @property
    def delete_chat_photo(self) -> bool | None: ...
    @property
    def group_chat_created(self) -> bool | None: ...
    @property
    def supergroup_chat_created(self) -> bool | None: ...
    @property
    def channel_chat_created(self) -> bool | None: ...
    @property
    def message_auto_delete_timer_changed(self) -> NoReturn: ...
    @property
    def migrate_to_chat_id(self) -> int | None: ...
    @property
    def migrate_from_chat_id(self) -> int | None: ...
    @property
    def pinned_message(self) -> Message | InaccessibleMessage | None: ...
    @property
    def invoice(self) -> NoReturn: ...
    @property
    def successful_payment(self) -> NoReturn: ...
    @property
    def refunded_payment(self) -> NoReturn: ...
    @property
    def users_shared(self) -> NoReturn: ...
    @property
    def chat_shared(self) -> NoReturn: ...
    @property
    def gift(self) -> NoReturn: ...
    @property
    def unique_gift(self) -> NoReturn: ...
    @property
    def gift_upgrade_sent(self) -> NoReturn: ...
    @property
    def connected_website(self) -> str | None: ...
    @property
    def write_access_allowed(self) -> NoReturn: ...
    @property
    def passport_data(self) -> NoReturn: ...
    @property
    def proximity_alert_triggered(self) -> NoReturn: ...
    @property
    def boost_added(self) -> NoReturn: ...
    @property
    def chat_background_set(self) -> NoReturn: ...
    @property
    def checklist_tasks_done(self) -> NoReturn: ...
    @property
    def checklist_tasks_added(self) -> NoReturn: ...
    @property
    def direct_message_price_changed(self) -> NoReturn: ...
    @property
    def forum_topic_created(self) -> NoReturn: ...
    @property
    def forum_topic_edited(self) -> NoReturn: ...
    @property
    def forum_topic_closed(self) -> NoReturn: ...
    @property
    def forum_topic_reopened(self) -> NoReturn: ...
    @property
    def general_forum_topic_hidden(self) -> NoReturn: ...
    @property
    def general_forum_topic_unhidden(self) -> NoReturn: ...
    @property
    def giveaway_created(self) -> NoReturn: ...
    @property
    def giveaway(self) -> NoReturn: ...
    @property
    def giveaway_winners(self) -> NoReturn: ...
    @property
    def giveaway_completed(self) -> NoReturn: ...
    @property
    def managed_bot_created(self) -> NoReturn: ...
    @property
    def paid_message_price_changed(self) -> NoReturn: ...
    @property
    def poll_option_added(self) -> NoReturn: ...
    @property
    def poll_option_deleted(self) -> NoReturn: ...
    @property
    def suggested_post_approved(self) -> NoReturn: ...
    @property
    def suggested_post_approval_failed(self) -> NoReturn: ...
    @property
    def suggested_post_declined(self) -> NoReturn: ...
    @property
    def suggested_post_paid(self) -> NoReturn: ...
    @property
    def suggested_post_refunded(self) -> NoReturn: ...
    @property
    def video_chat_scheduled(self) -> NoReturn: ...
    @property
    def video_chat_started(self) -> NoReturn: ...
    @property
    def video_chat_ended(self) -> NoReturn: ...
    @property
    def video_chat_participants_invited(self) -> NoReturn: ...
    @property
    def web_app_data(self) -> NoReturn: ...
    @property
    def reply_markup(self) -> InlineKeyboardMarkup | None: ...
    @property
    def rich_message(self) -> NoReturn: ...
    @property
    def receiver_user(self) -> User | None: ...
    @property
    def ephemeral_message_id(self) -> int | None: ...
    @property
    def community_chat_added(self) -> NoReturn: ...
    @property
    def community_chat_removed(self) -> NoReturn: ...
    @property
    def community_chat_joined(self) -> NoReturn: ...
    @property
    def widget(self) -> NoReturn: ...
    @property
    def paid_messages_waived(self) -> NoReturn: ...
    @property
    def ton_wallet_transfer(self) -> NoReturn: ...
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

@disjoint_base
class MessageEntity(TelegramObject):
    def __new__(
        cls,
        *,
        type: str,
        offset: int,
        length: int,
        url: str | None = None,
        user: User | dict[str, Any] | None = None,
        language: str | None = None,
        custom_emoji_id: str | None = None,
        unix_time: int | None = None,
        date_time_format: str | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def type(self) -> str: ...
    @property
    def offset(self) -> int: ...
    @property
    def length(self) -> int: ...
    @property
    def url(self) -> str | None: ...
    @property
    def user(self) -> User | None: ...
    @property
    def language(self) -> str | None: ...
    @property
    def custom_emoji_id(self) -> str | None: ...
    @property
    def unix_time(self) -> int | None: ...
    @property
    def date_time_format(self) -> str | None: ...

@disjoint_base
class MessageOriginUser(MessageOrigin):
    def __new__(
        cls,
        *,
        type: str = "user",
        date: datetime | int | float,
        sender_user: User | dict[str, Any],
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def type(self) -> str: ...
    @property
    def date(self) -> datetime: ...
    @property
    def sender_user(self) -> User: ...

@disjoint_base
class MessageOriginHiddenUser(MessageOrigin):
    def __new__(
        cls,
        *,
        type: str = "hidden_user",
        date: datetime | int | float,
        sender_user_name: str,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def type(self) -> str: ...
    @property
    def date(self) -> datetime: ...
    @property
    def sender_user_name(self) -> str: ...

@disjoint_base
class MessageOriginChat(MessageOrigin):
    def __new__(
        cls,
        *,
        type: str = "chat",
        date: datetime | int | float,
        sender_chat: Chat | dict[str, Any],
        author_signature: str | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def type(self) -> str: ...
    @property
    def date(self) -> datetime: ...
    @property
    def sender_chat(self) -> Chat: ...
    @property
    def author_signature(self) -> str | None: ...

@disjoint_base
class MessageOriginChannel(MessageOrigin):
    def __new__(
        cls,
        *,
        type: str = "channel",
        date: datetime | int | float,
        chat: Chat | dict[str, Any],
        message_id: int,
        author_signature: str | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def type(self) -> str: ...
    @property
    def date(self) -> datetime: ...
    @property
    def chat(self) -> Chat: ...
    @property
    def message_id(self) -> int: ...
    @property
    def author_signature(self) -> str | None: ...

@disjoint_base
class PhotoSize(TelegramObject):
    def __new__(
        cls,
        *,
        file_id: str,
        file_unique_id: str,
        width: int,
        height: int,
        file_size: int | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def file_id(self) -> str: ...
    @property
    def file_unique_id(self) -> str: ...
    @property
    def width(self) -> int: ...
    @property
    def height(self) -> int: ...
    @property
    def file_size(self) -> int | None: ...

@disjoint_base
class ReplyParameters(TelegramObject):
    def __new__(
        cls,
        *,
        message_id: int | None = None,
        chat_id: int | str | None = None,
        allow_sending_without_reply: bool | Default | None = ...,
        quote: str | None = None,
        quote_parse_mode: str | Default | None = ...,
        quote_entities: Sequence[MessageEntity | dict[str, Any]] | None = None,
        quote_position: int | None = None,
        checklist_task_id: int | None = None,
        poll_option_id: str | None = None,
        ephemeral_message_id: int | None = None,
        quote_rich_texts: Any | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object as a fresh ``dict`` of its bytes (D108)."""
    @property
    def raw_json(self) -> bytes:
        """Canonical ``to_json()`` bytes of this constructed object (D108)."""
    @property
    def message_id(self) -> int | None: ...
    @property
    def chat_id(self) -> int | str | None: ...
    @property
    def allow_sending_without_reply(self) -> bool | None: ...
    @property
    def quote(self) -> str | None: ...
    @property
    def quote_parse_mode(self) -> str | None: ...
    @property
    def quote_entities(self) -> tuple[MessageEntity, ...] | None: ...
    @property
    def quote_position(self) -> int | None: ...
    @property
    def checklist_task_id(self) -> int | None: ...
    @property
    def poll_option_id(self) -> str | None: ...
    @property
    def ephemeral_message_id(self) -> int | None: ...
    @property
    def quote_rich_texts(self) -> NoReturn: ...

@disjoint_base
class TextQuote(TelegramObject):
    def __new__(
        cls,
        *,
        text: str,
        position: int,
        entities: Sequence[MessageEntity | dict[str, Any]] | None = None,
        is_manual: bool | None = None,
        rich_texts: Any | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def text(self) -> str: ...
    @property
    def position(self) -> int: ...
    @property
    def entities(self) -> tuple[MessageEntity, ...] | None: ...
    @property
    def is_manual(self) -> bool | None: ...
    @property
    def rich_texts(self) -> NoReturn: ...

@disjoint_base
class User(TelegramObject):
    def __new__(
        cls,
        *,
        id: int,
        is_bot: bool,
        first_name: str,
        last_name: str | None = None,
        username: str | None = None,
        language_code: str | None = None,
        is_premium: bool | None = None,
        added_to_attachment_menu: bool | None = None,
        **extras: Any,
    ) -> Self: ...
    @property
    def raw(self) -> dict[str, Any]:
        """The object's bytes as a fresh ``dict`` (D108)."""
    @property
    def raw_json(self) -> bytes:
        """As received, or canonical ``to_json()`` bytes when constructed / replaced (D108)."""
    @property
    def id(self) -> int: ...
    @property
    def is_bot(self) -> bool: ...
    @property
    def first_name(self) -> str: ...
    @property
    def last_name(self) -> str | None: ...
    @property
    def username(self) -> str | None: ...
    @property
    def language_code(self) -> str | None: ...
    @property
    def is_premium(self) -> bool | None: ...
    @property
    def added_to_attachment_menu(self) -> bool | None: ...
    @property
    def full_name(self) -> str:
        """``first_name``, then ``last_name`` when it is not empty."""
    def mention_html(self, name: str | None = None) -> str:
        """An HTML link to the user (``tg://user?id=...``); ``name`` (default ``full_name``) is
        escaped."""

@final
class RoutingKeys:
    """What a router reads, in one call per update (13 B14, E-09).

    An event outside the spike set (``edited_channel_post``, ``business_message``, ...) sets
    ``event_type`` only.
    """
    @property
    def event_type(self) -> str | None: ...
    @property
    def command(self) -> tuple[str, str, str | None, str | None] | None:
        """``(prefix, name, mention, args)``, split as 3.x ``Command.extract_command``."""
    @property
    def text(self) -> str | None: ...
    @property
    def callback_data(self) -> str | None: ...
    @property
    def chat_type(self) -> str | None: ...
    @property
    def content_kind(self) -> str | None: ...

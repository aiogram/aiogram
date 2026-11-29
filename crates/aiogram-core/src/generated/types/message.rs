// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `Message`: Bot API 10.5, `.butcher/types/Message/entity.json` at 2a678e8e.
//! Hot: `message_id`, `date`, `chat`, `message_thread_id`, `from`, `reply_to_message`, `text`,
//! `entities`, `photo`, `caption`, `caption_entities`, `reply_markup`; every other field is in
//! the sorted cold vec.

use crate::decode::{
    ColdField, Cursor, Decode, DecodeResult, Field, Kind, Meta, Raw, Table, Union, UnixTime,
    cold_finish, cold_set, required,
};
use crate::generated::types::{
    Chat, InlineKeyboardMarkup, LinkPreviewOptions, MessageEntity, PhotoSize, TextQuote, User,
};
use crate::generated::unions::{MaybeInaccessibleMessage, MessageOrigin};

/// Field ids of `Message` (table order).
pub(crate) mod field {
    pub(crate) const MESSAGE_ID: u16 = 0;
    pub(crate) const DATE: u16 = 1;
    pub(crate) const CHAT: u16 = 2;
    pub(crate) const MESSAGE_THREAD_ID: u16 = 3;
    pub(crate) const DIRECT_MESSAGES_TOPIC: u16 = 4;
    pub(crate) const FROM: u16 = 5;
    pub(crate) const SENDER_CHAT: u16 = 6;
    pub(crate) const SENDER_BOOST_COUNT: u16 = 7;
    pub(crate) const SENDER_BUSINESS_BOT: u16 = 8;
    pub(crate) const SENDER_TAG: u16 = 9;
    pub(crate) const GUEST_QUERY_ID: u16 = 10;
    pub(crate) const BUSINESS_CONNECTION_ID: u16 = 11;
    pub(crate) const FORWARD_ORIGIN: u16 = 12;
    pub(crate) const IS_TOPIC_MESSAGE: u16 = 13;
    pub(crate) const IS_AUTOMATIC_FORWARD: u16 = 14;
    pub(crate) const REPLY_TO_MESSAGE: u16 = 15;
    pub(crate) const EXTERNAL_REPLY: u16 = 16;
    pub(crate) const QUOTE: u16 = 17;
    pub(crate) const REPLY_TO_STORY: u16 = 18;
    pub(crate) const REPLY_TO_CHECKLIST_TASK_ID: u16 = 19;
    pub(crate) const REPLY_TO_POLL_OPTION_ID: u16 = 20;
    pub(crate) const VIA_BOT: u16 = 21;
    pub(crate) const GUEST_BOT_CALLER_USER: u16 = 22;
    pub(crate) const GUEST_BOT_CALLER_CHAT: u16 = 23;
    pub(crate) const EDIT_DATE: u16 = 24;
    pub(crate) const HAS_PROTECTED_CONTENT: u16 = 25;
    pub(crate) const IS_FROM_OFFLINE: u16 = 26;
    pub(crate) const IS_PAID_POST: u16 = 27;
    pub(crate) const MEDIA_GROUP_ID: u16 = 28;
    pub(crate) const AUTHOR_SIGNATURE: u16 = 29;
    pub(crate) const PAID_STAR_COUNT: u16 = 30;
    pub(crate) const TEXT: u16 = 31;
    pub(crate) const ENTITIES: u16 = 32;
    pub(crate) const LINK_PREVIEW_OPTIONS: u16 = 33;
    pub(crate) const SUGGESTED_POST_INFO: u16 = 34;
    pub(crate) const EFFECT_ID: u16 = 35;
    pub(crate) const ANIMATION: u16 = 36;
    pub(crate) const AUDIO: u16 = 37;
    pub(crate) const DOCUMENT: u16 = 38;
    pub(crate) const LIVE_PHOTO: u16 = 39;
    pub(crate) const PAID_MEDIA: u16 = 40;
    pub(crate) const PHOTO: u16 = 41;
    pub(crate) const STICKER: u16 = 42;
    pub(crate) const STORY: u16 = 43;
    pub(crate) const VIDEO: u16 = 44;
    pub(crate) const VIDEO_NOTE: u16 = 45;
    pub(crate) const VOICE: u16 = 46;
    pub(crate) const CAPTION: u16 = 47;
    pub(crate) const CAPTION_ENTITIES: u16 = 48;
    pub(crate) const SHOW_CAPTION_ABOVE_MEDIA: u16 = 49;
    pub(crate) const HAS_MEDIA_SPOILER: u16 = 50;
    pub(crate) const CHECKLIST: u16 = 51;
    pub(crate) const CONTACT: u16 = 52;
    pub(crate) const DICE: u16 = 53;
    pub(crate) const GAME: u16 = 54;
    pub(crate) const POLL: u16 = 55;
    pub(crate) const VENUE: u16 = 56;
    pub(crate) const LOCATION: u16 = 57;
    pub(crate) const NEW_CHAT_MEMBERS: u16 = 58;
    pub(crate) const LEFT_CHAT_MEMBER: u16 = 59;
    pub(crate) const CHAT_OWNER_LEFT: u16 = 60;
    pub(crate) const CHAT_OWNER_CHANGED: u16 = 61;
    pub(crate) const NEW_CHAT_TITLE: u16 = 62;
    pub(crate) const NEW_CHAT_PHOTO: u16 = 63;
    pub(crate) const DELETE_CHAT_PHOTO: u16 = 64;
    pub(crate) const GROUP_CHAT_CREATED: u16 = 65;
    pub(crate) const SUPERGROUP_CHAT_CREATED: u16 = 66;
    pub(crate) const CHANNEL_CHAT_CREATED: u16 = 67;
    pub(crate) const MESSAGE_AUTO_DELETE_TIMER_CHANGED: u16 = 68;
    pub(crate) const MIGRATE_TO_CHAT_ID: u16 = 69;
    pub(crate) const MIGRATE_FROM_CHAT_ID: u16 = 70;
    pub(crate) const PINNED_MESSAGE: u16 = 71;
    pub(crate) const INVOICE: u16 = 72;
    pub(crate) const SUCCESSFUL_PAYMENT: u16 = 73;
    pub(crate) const REFUNDED_PAYMENT: u16 = 74;
    pub(crate) const USERS_SHARED: u16 = 75;
    pub(crate) const CHAT_SHARED: u16 = 76;
    pub(crate) const GIFT: u16 = 77;
    pub(crate) const UNIQUE_GIFT: u16 = 78;
    pub(crate) const GIFT_UPGRADE_SENT: u16 = 79;
    pub(crate) const CONNECTED_WEBSITE: u16 = 80;
    pub(crate) const WRITE_ACCESS_ALLOWED: u16 = 81;
    pub(crate) const PASSPORT_DATA: u16 = 82;
    pub(crate) const PROXIMITY_ALERT_TRIGGERED: u16 = 83;
    pub(crate) const BOOST_ADDED: u16 = 84;
    pub(crate) const CHAT_BACKGROUND_SET: u16 = 85;
    pub(crate) const CHECKLIST_TASKS_DONE: u16 = 86;
    pub(crate) const CHECKLIST_TASKS_ADDED: u16 = 87;
    pub(crate) const DIRECT_MESSAGE_PRICE_CHANGED: u16 = 88;
    pub(crate) const FORUM_TOPIC_CREATED: u16 = 89;
    pub(crate) const FORUM_TOPIC_EDITED: u16 = 90;
    pub(crate) const FORUM_TOPIC_CLOSED: u16 = 91;
    pub(crate) const FORUM_TOPIC_REOPENED: u16 = 92;
    pub(crate) const GENERAL_FORUM_TOPIC_HIDDEN: u16 = 93;
    pub(crate) const GENERAL_FORUM_TOPIC_UNHIDDEN: u16 = 94;
    pub(crate) const GIVEAWAY_CREATED: u16 = 95;
    pub(crate) const GIVEAWAY: u16 = 96;
    pub(crate) const GIVEAWAY_WINNERS: u16 = 97;
    pub(crate) const GIVEAWAY_COMPLETED: u16 = 98;
    pub(crate) const MANAGED_BOT_CREATED: u16 = 99;
    pub(crate) const PAID_MESSAGE_PRICE_CHANGED: u16 = 100;
    pub(crate) const POLL_OPTION_ADDED: u16 = 101;
    pub(crate) const POLL_OPTION_DELETED: u16 = 102;
    pub(crate) const SUGGESTED_POST_APPROVED: u16 = 103;
    pub(crate) const SUGGESTED_POST_APPROVAL_FAILED: u16 = 104;
    pub(crate) const SUGGESTED_POST_DECLINED: u16 = 105;
    pub(crate) const SUGGESTED_POST_PAID: u16 = 106;
    pub(crate) const SUGGESTED_POST_REFUNDED: u16 = 107;
    pub(crate) const VIDEO_CHAT_SCHEDULED: u16 = 108;
    pub(crate) const VIDEO_CHAT_STARTED: u16 = 109;
    pub(crate) const VIDEO_CHAT_ENDED: u16 = 110;
    pub(crate) const VIDEO_CHAT_PARTICIPANTS_INVITED: u16 = 111;
    pub(crate) const WEB_APP_DATA: u16 = 112;
    pub(crate) const REPLY_MARKUP: u16 = 113;
    pub(crate) const RICH_MESSAGE: u16 = 114;
    pub(crate) const RECEIVER_USER: u16 = 115;
    pub(crate) const EPHEMERAL_MESSAGE_ID: u16 = 116;
    pub(crate) const COMMUNITY_CHAT_ADDED: u16 = 117;
    pub(crate) const COMMUNITY_CHAT_REMOVED: u16 = 118;
    pub(crate) const COMMUNITY_CHAT_JOINED: u16 = 119;
    pub(crate) const WIDGET: u16 = 120;
    pub(crate) const PAID_MESSAGES_WAIVED: u16 = 121;
    pub(crate) const TON_WALLET_TRANSFER: u16 = 122;
}

#[derive(Debug)]
pub(crate) struct Message {
    pub(crate) meta: Meta<[u64; 2]>,
    pub(crate) message_id: i64,
    pub(crate) date: UnixTime,
    pub(crate) chat: Chat,
    pub(crate) message_thread_id: Option<i64>,
    pub(crate) from_user: Option<User>,
    pub(crate) reply_to_message: Option<Box<Message>>,
    pub(crate) text: Option<Box<str>>,
    pub(crate) entities: Option<Box<[MessageEntity]>>,
    pub(crate) photo: Option<Box<[PhotoSize]>>,
    pub(crate) caption: Option<Box<str>>,
    pub(crate) caption_entities: Option<Box<[MessageEntity]>>,
    pub(crate) reply_markup: Option<InlineKeyboardMarkup>,
    /// sorted by field id
    pub(crate) cold: Box<[MessageCold]>,
}

#[derive(Debug)]
pub(crate) enum MessageCold {
    SenderChat(Box<Chat>),
    SenderBoostCount(i64),
    SenderBusinessBot(Box<User>),
    SenderTag(Box<str>),
    GuestQueryId(Box<str>),
    BusinessConnectionId(Box<str>),
    ForwardOrigin(Box<MessageOrigin>),
    IsTopicMessage(bool),
    IsAutomaticForward(bool),
    Quote(Box<TextQuote>),
    ReplyToChecklistTaskId(i64),
    ReplyToPollOptionId(Box<str>),
    ViaBot(Box<User>),
    GuestBotCallerUser(Box<User>),
    GuestBotCallerChat(Box<Chat>),
    EditDate(i64),
    HasProtectedContent(bool),
    IsFromOffline(bool),
    IsPaidPost(bool),
    MediaGroupId(Box<str>),
    AuthorSignature(Box<str>),
    PaidStarCount(i64),
    LinkPreviewOptions(Box<LinkPreviewOptions>),
    EffectId(Box<str>),
    ShowCaptionAboveMedia(bool),
    HasMediaSpoiler(bool),
    NewChatMembers(Box<[User]>),
    LeftChatMember(Box<User>),
    NewChatTitle(Box<str>),
    NewChatPhoto(Box<[PhotoSize]>),
    DeleteChatPhoto(bool),
    GroupChatCreated(bool),
    SupergroupChatCreated(bool),
    ChannelChatCreated(bool),
    MigrateToChatId(i64),
    MigrateFromChatId(i64),
    PinnedMessage(Box<MaybeInaccessibleMessage>),
    ConnectedWebsite(Box<str>),
    ReceiverUser(Box<User>),
    EphemeralMessageId(i64),
    /// a field outside the decoded set, by id
    Opaque(u16, Raw),
}

impl ColdField for MessageCold {
    fn id(&self) -> u16 {
        match self {
            Self::SenderChat(_) => field::SENDER_CHAT,
            Self::SenderBoostCount(_) => field::SENDER_BOOST_COUNT,
            Self::SenderBusinessBot(_) => field::SENDER_BUSINESS_BOT,
            Self::SenderTag(_) => field::SENDER_TAG,
            Self::GuestQueryId(_) => field::GUEST_QUERY_ID,
            Self::BusinessConnectionId(_) => field::BUSINESS_CONNECTION_ID,
            Self::ForwardOrigin(_) => field::FORWARD_ORIGIN,
            Self::IsTopicMessage(_) => field::IS_TOPIC_MESSAGE,
            Self::IsAutomaticForward(_) => field::IS_AUTOMATIC_FORWARD,
            Self::Quote(_) => field::QUOTE,
            Self::ReplyToChecklistTaskId(_) => field::REPLY_TO_CHECKLIST_TASK_ID,
            Self::ReplyToPollOptionId(_) => field::REPLY_TO_POLL_OPTION_ID,
            Self::ViaBot(_) => field::VIA_BOT,
            Self::GuestBotCallerUser(_) => field::GUEST_BOT_CALLER_USER,
            Self::GuestBotCallerChat(_) => field::GUEST_BOT_CALLER_CHAT,
            Self::EditDate(_) => field::EDIT_DATE,
            Self::HasProtectedContent(_) => field::HAS_PROTECTED_CONTENT,
            Self::IsFromOffline(_) => field::IS_FROM_OFFLINE,
            Self::IsPaidPost(_) => field::IS_PAID_POST,
            Self::MediaGroupId(_) => field::MEDIA_GROUP_ID,
            Self::AuthorSignature(_) => field::AUTHOR_SIGNATURE,
            Self::PaidStarCount(_) => field::PAID_STAR_COUNT,
            Self::LinkPreviewOptions(_) => field::LINK_PREVIEW_OPTIONS,
            Self::EffectId(_) => field::EFFECT_ID,
            Self::ShowCaptionAboveMedia(_) => field::SHOW_CAPTION_ABOVE_MEDIA,
            Self::HasMediaSpoiler(_) => field::HAS_MEDIA_SPOILER,
            Self::NewChatMembers(_) => field::NEW_CHAT_MEMBERS,
            Self::LeftChatMember(_) => field::LEFT_CHAT_MEMBER,
            Self::NewChatTitle(_) => field::NEW_CHAT_TITLE,
            Self::NewChatPhoto(_) => field::NEW_CHAT_PHOTO,
            Self::DeleteChatPhoto(_) => field::DELETE_CHAT_PHOTO,
            Self::GroupChatCreated(_) => field::GROUP_CHAT_CREATED,
            Self::SupergroupChatCreated(_) => field::SUPERGROUP_CHAT_CREATED,
            Self::ChannelChatCreated(_) => field::CHANNEL_CHAT_CREATED,
            Self::MigrateToChatId(_) => field::MIGRATE_TO_CHAT_ID,
            Self::MigrateFromChatId(_) => field::MIGRATE_FROM_CHAT_ID,
            Self::PinnedMessage(_) => field::PINNED_MESSAGE,
            Self::ConnectedWebsite(_) => field::CONNECTED_WEBSITE,
            Self::ReceiverUser(_) => field::RECEIVER_USER,
            Self::EphemeralMessageId(_) => field::EPHEMERAL_MESSAGE_ID,
            Self::Opaque(id, _) => *id,
        }
    }
}

#[derive(Default)]
pub(crate) struct MessagePartial {
    message_id: Option<i64>,
    date: Option<UnixTime>,
    chat: Option<Chat>,
    message_thread_id: Option<i64>,
    from_user: Option<User>,
    reply_to_message: Option<Box<Message>>,
    text: Option<Box<str>>,
    entities: Option<Box<[MessageEntity]>>,
    photo: Option<Box<[PhotoSize]>>,
    caption: Option<Box<str>>,
    caption_entities: Option<Box<[MessageEntity]>>,
    reply_markup: Option<InlineKeyboardMarkup>,
    cold: Vec<MessageCold>,
}

pub(crate) static MESSAGE: Table = Table {
    fields: &[
        Field::new("message_id", Kind::I64, true, false),
        Field::new("date", Kind::UnixTime, true, false),
        Field::new("chat", Kind::Object, true, false),
        Field::new("message_thread_id", Kind::I64, false, false),
        Field::new("direct_messages_topic", Kind::Opaque, false, true),
        Field::new("from", Kind::Object, false, false),
        Field::new("sender_chat", Kind::Object, false, true),
        Field::new("sender_boost_count", Kind::I64, false, true),
        Field::new("sender_business_bot", Kind::Object, false, true),
        Field::new("sender_tag", Kind::Str, false, true),
        Field::new("guest_query_id", Kind::Str, false, true),
        Field::new("business_connection_id", Kind::Str, false, true),
        Field::new("forward_origin", Kind::Object, false, true),
        Field::new("is_topic_message", Kind::Bool, false, true),
        Field::new("is_automatic_forward", Kind::Bool, false, true),
        Field::new("reply_to_message", Kind::Object, false, false),
        Field::new("external_reply", Kind::Opaque, false, true),
        Field::new("quote", Kind::Object, false, true),
        Field::new("reply_to_story", Kind::Opaque, false, true),
        Field::new("reply_to_checklist_task_id", Kind::I64, false, true),
        Field::new("reply_to_poll_option_id", Kind::Str, false, true),
        Field::new("via_bot", Kind::Object, false, true),
        Field::new("guest_bot_caller_user", Kind::Object, false, true),
        Field::new("guest_bot_caller_chat", Kind::Object, false, true),
        Field::new("edit_date", Kind::I64, false, true),
        Field::new("has_protected_content", Kind::Bool, false, true),
        Field::new("is_from_offline", Kind::Bool, false, true),
        Field::new("is_paid_post", Kind::Bool, false, true),
        Field::new("media_group_id", Kind::Str, false, true),
        Field::new("author_signature", Kind::Str, false, true),
        Field::new("paid_star_count", Kind::I64, false, true),
        Field::new("text", Kind::Str, false, false),
        Field::new("entities", Kind::Array, false, false),
        Field::new("link_preview_options", Kind::Object, false, true),
        Field::new("suggested_post_info", Kind::Opaque, false, true),
        Field::new("effect_id", Kind::Str, false, true),
        Field::new("animation", Kind::Opaque, false, true),
        Field::new("audio", Kind::Opaque, false, true),
        Field::new("document", Kind::Opaque, false, true),
        Field::new("live_photo", Kind::Opaque, false, true),
        Field::new("paid_media", Kind::Opaque, false, true),
        Field::new("photo", Kind::Array, false, false),
        Field::new("sticker", Kind::Opaque, false, true),
        Field::new("story", Kind::Opaque, false, true),
        Field::new("video", Kind::Opaque, false, true),
        Field::new("video_note", Kind::Opaque, false, true),
        Field::new("voice", Kind::Opaque, false, true),
        Field::new("caption", Kind::Str, false, false),
        Field::new("caption_entities", Kind::Array, false, false),
        Field::new("show_caption_above_media", Kind::Bool, false, true),
        Field::new("has_media_spoiler", Kind::Bool, false, true),
        Field::new("checklist", Kind::Opaque, false, true),
        Field::new("contact", Kind::Opaque, false, true),
        Field::new("dice", Kind::Opaque, false, true),
        Field::new("game", Kind::Opaque, false, true),
        Field::new("poll", Kind::Opaque, false, true),
        Field::new("venue", Kind::Opaque, false, true),
        Field::new("location", Kind::Opaque, false, true),
        Field::new("new_chat_members", Kind::Array, false, true),
        Field::new("left_chat_member", Kind::Object, false, true),
        Field::new("chat_owner_left", Kind::Opaque, false, true),
        Field::new("chat_owner_changed", Kind::Opaque, false, true),
        Field::new("new_chat_title", Kind::Str, false, true),
        Field::new("new_chat_photo", Kind::Array, false, true),
        Field::new("delete_chat_photo", Kind::Bool, false, true),
        Field::new("group_chat_created", Kind::Bool, false, true),
        Field::new("supergroup_chat_created", Kind::Bool, false, true),
        Field::new("channel_chat_created", Kind::Bool, false, true),
        Field::new(
            "message_auto_delete_timer_changed",
            Kind::Opaque,
            false,
            true,
        ),
        Field::new("migrate_to_chat_id", Kind::I64, false, true),
        Field::new("migrate_from_chat_id", Kind::I64, false, true),
        Field::new("pinned_message", Kind::Object, false, true),
        Field::new("invoice", Kind::Opaque, false, true),
        Field::new("successful_payment", Kind::Opaque, false, true),
        Field::new("refunded_payment", Kind::Opaque, false, true),
        Field::new("users_shared", Kind::Opaque, false, true),
        Field::new("chat_shared", Kind::Opaque, false, true),
        Field::new("gift", Kind::Opaque, false, true),
        Field::new("unique_gift", Kind::Opaque, false, true),
        Field::new("gift_upgrade_sent", Kind::Opaque, false, true),
        Field::new("connected_website", Kind::Str, false, true),
        Field::new("write_access_allowed", Kind::Opaque, false, true),
        Field::new("passport_data", Kind::Opaque, false, true),
        Field::new("proximity_alert_triggered", Kind::Opaque, false, true),
        Field::new("boost_added", Kind::Opaque, false, true),
        Field::new("chat_background_set", Kind::Opaque, false, true),
        Field::new("checklist_tasks_done", Kind::Opaque, false, true),
        Field::new("checklist_tasks_added", Kind::Opaque, false, true),
        Field::new("direct_message_price_changed", Kind::Opaque, false, true),
        Field::new("forum_topic_created", Kind::Opaque, false, true),
        Field::new("forum_topic_edited", Kind::Opaque, false, true),
        Field::new("forum_topic_closed", Kind::Opaque, false, true),
        Field::new("forum_topic_reopened", Kind::Opaque, false, true),
        Field::new("general_forum_topic_hidden", Kind::Opaque, false, true),
        Field::new("general_forum_topic_unhidden", Kind::Opaque, false, true),
        Field::new("giveaway_created", Kind::Opaque, false, true),
        Field::new("giveaway", Kind::Opaque, false, true),
        Field::new("giveaway_winners", Kind::Opaque, false, true),
        Field::new("giveaway_completed", Kind::Opaque, false, true),
        Field::new("managed_bot_created", Kind::Opaque, false, true),
        Field::new("paid_message_price_changed", Kind::Opaque, false, true),
        Field::new("poll_option_added", Kind::Opaque, false, true),
        Field::new("poll_option_deleted", Kind::Opaque, false, true),
        Field::new("suggested_post_approved", Kind::Opaque, false, true),
        Field::new("suggested_post_approval_failed", Kind::Opaque, false, true),
        Field::new("suggested_post_declined", Kind::Opaque, false, true),
        Field::new("suggested_post_paid", Kind::Opaque, false, true),
        Field::new("suggested_post_refunded", Kind::Opaque, false, true),
        Field::new("video_chat_scheduled", Kind::Opaque, false, true),
        Field::new("video_chat_started", Kind::Opaque, false, true),
        Field::new("video_chat_ended", Kind::Opaque, false, true),
        Field::new("video_chat_participants_invited", Kind::Opaque, false, true),
        Field::new("web_app_data", Kind::Opaque, false, true),
        Field::new("reply_markup", Kind::Object, false, false),
        Field::new("rich_message", Kind::Opaque, false, true),
        Field::new("receiver_user", Kind::Object, false, true),
        Field::new("ephemeral_message_id", Kind::I64, false, true),
        Field::new("community_chat_added", Kind::Opaque, false, true),
        Field::new("community_chat_removed", Kind::Opaque, false, true),
        Field::new("community_chat_joined", Kind::Opaque, false, true),
        Field::new("widget", Kind::Opaque, false, true),
        Field::new("paid_messages_waived", Kind::Opaque, false, true),
        Field::new("ton_wallet_transfer", Kind::Opaque, false, true),
    ],
    keys: &[
        ("animation", 36),
        ("audio", 37),
        ("author_signature", 29),
        ("boost_added", 84),
        ("business_connection_id", 11),
        ("caption", 47),
        ("caption_entities", 48),
        ("channel_chat_created", 67),
        ("chat", 2),
        ("chat_background_set", 85),
        ("chat_owner_changed", 61),
        ("chat_owner_left", 60),
        ("chat_shared", 76),
        ("checklist", 51),
        ("checklist_tasks_added", 87),
        ("checklist_tasks_done", 86),
        ("community_chat_added", 117),
        ("community_chat_joined", 119),
        ("community_chat_removed", 118),
        ("connected_website", 80),
        ("contact", 52),
        ("date", 1),
        ("delete_chat_photo", 64),
        ("dice", 53),
        ("direct_message_price_changed", 88),
        ("direct_messages_topic", 4),
        ("document", 38),
        ("edit_date", 24),
        ("effect_id", 35),
        ("entities", 32),
        ("ephemeral_message_id", 116),
        ("external_reply", 16),
        ("forum_topic_closed", 91),
        ("forum_topic_created", 89),
        ("forum_topic_edited", 90),
        ("forum_topic_reopened", 92),
        ("forward_origin", 12),
        ("from", 5),
        ("from_user", 5),
        ("game", 54),
        ("general_forum_topic_hidden", 93),
        ("general_forum_topic_unhidden", 94),
        ("gift", 77),
        ("gift_upgrade_sent", 79),
        ("giveaway", 96),
        ("giveaway_completed", 98),
        ("giveaway_created", 95),
        ("giveaway_winners", 97),
        ("group_chat_created", 65),
        ("guest_bot_caller_chat", 23),
        ("guest_bot_caller_user", 22),
        ("guest_query_id", 10),
        ("has_media_spoiler", 50),
        ("has_protected_content", 25),
        ("invoice", 72),
        ("is_automatic_forward", 14),
        ("is_from_offline", 26),
        ("is_paid_post", 27),
        ("is_topic_message", 13),
        ("left_chat_member", 59),
        ("link_preview_options", 33),
        ("live_photo", 39),
        ("location", 57),
        ("managed_bot_created", 99),
        ("media_group_id", 28),
        ("message_auto_delete_timer_changed", 68),
        ("message_id", 0),
        ("message_thread_id", 3),
        ("migrate_from_chat_id", 70),
        ("migrate_to_chat_id", 69),
        ("new_chat_members", 58),
        ("new_chat_photo", 63),
        ("new_chat_title", 62),
        ("paid_media", 40),
        ("paid_message_price_changed", 100),
        ("paid_messages_waived", 121),
        ("paid_star_count", 30),
        ("passport_data", 82),
        ("photo", 41),
        ("pinned_message", 71),
        ("poll", 55),
        ("poll_option_added", 101),
        ("poll_option_deleted", 102),
        ("proximity_alert_triggered", 83),
        ("quote", 17),
        ("receiver_user", 115),
        ("refunded_payment", 74),
        ("reply_markup", 113),
        ("reply_to_checklist_task_id", 19),
        ("reply_to_message", 15),
        ("reply_to_poll_option_id", 20),
        ("reply_to_story", 18),
        ("rich_message", 114),
        ("sender_boost_count", 7),
        ("sender_business_bot", 8),
        ("sender_chat", 6),
        ("sender_tag", 9),
        ("show_caption_above_media", 49),
        ("sticker", 42),
        ("story", 43),
        ("successful_payment", 73),
        ("suggested_post_approval_failed", 104),
        ("suggested_post_approved", 103),
        ("suggested_post_declined", 105),
        ("suggested_post_info", 34),
        ("suggested_post_paid", 106),
        ("suggested_post_refunded", 107),
        ("supergroup_chat_created", 66),
        ("text", 31),
        ("ton_wallet_transfer", 122),
        ("unique_gift", 78),
        ("users_shared", 75),
        ("venue", 56),
        ("via_bot", 21),
        ("video", 44),
        ("video_chat_ended", 110),
        ("video_chat_participants_invited", 111),
        ("video_chat_scheduled", 108),
        ("video_chat_started", 109),
        ("video_note", 45),
        ("voice", 46),
        ("web_app_data", 112),
        ("widget", 120),
        ("write_access_allowed", 81),
    ],
};

impl Decode for Message {
    const TABLE: &'static Table = &MESSAGE;
    type Partial = MessagePartial;
    type Bits = [u64; 2];

    fn set(p: &mut MessagePartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        use MessageCold as C;
        let cold = &mut p.cold;
        match id {
            field::MESSAGE_ID => p.message_id = c.opt(Cursor::i64)?,
            field::DATE => p.date = c.opt(Cursor::time)?,
            field::CHAT => p.chat = c.opt(Chat::decode)?,
            field::MESSAGE_THREAD_ID => p.message_thread_id = c.opt(Cursor::i64)?,
            field::FROM => p.from_user = c.opt(User::decode)?,
            field::REPLY_TO_MESSAGE => {
                p.reply_to_message = c.opt(|c| Message::decode(c).map(Box::new))?
            }
            field::TEXT => p.text = c.opt(Cursor::str)?,
            field::ENTITIES => p.entities = c.opt(|c| c.list(MessageEntity::decode))?,
            field::PHOTO => p.photo = c.opt(|c| c.list(PhotoSize::decode))?,
            field::CAPTION => p.caption = c.opt(Cursor::str)?,
            field::CAPTION_ENTITIES => {
                p.caption_entities = c.opt(|c| c.list(MessageEntity::decode))?
            }
            field::REPLY_MARKUP => p.reply_markup = c.opt(InlineKeyboardMarkup::decode)?,
            field::SENDER_CHAT => cold_set(
                cold,
                id,
                c.opt(|c| Chat::decode(c).map(Box::new))?.map(C::SenderChat),
            ),
            field::SENDER_BOOST_COUNT => {
                cold_set(cold, id, c.opt(Cursor::i64)?.map(C::SenderBoostCount))
            }
            field::SENDER_BUSINESS_BOT => cold_set(
                cold,
                id,
                c.opt(|c| User::decode(c).map(Box::new))?
                    .map(C::SenderBusinessBot),
            ),
            field::SENDER_TAG => cold_set(cold, id, c.opt(Cursor::str)?.map(C::SenderTag)),
            field::GUEST_QUERY_ID => cold_set(cold, id, c.opt(Cursor::str)?.map(C::GuestQueryId)),
            field::BUSINESS_CONNECTION_ID => {
                cold_set(cold, id, c.opt(Cursor::str)?.map(C::BusinessConnectionId))
            }
            field::FORWARD_ORIGIN => cold_set(
                cold,
                id,
                c.opt(|c| MessageOrigin::decode(c).map(Box::new))?
                    .map(C::ForwardOrigin),
            ),
            field::IS_TOPIC_MESSAGE => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::IsTopicMessage))
            }
            field::IS_AUTOMATIC_FORWARD => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::IsAutomaticForward))
            }
            field::QUOTE => cold_set(
                cold,
                id,
                c.opt(|c| TextQuote::decode(c).map(Box::new))?.map(C::Quote),
            ),
            field::REPLY_TO_CHECKLIST_TASK_ID => {
                cold_set(cold, id, c.opt(Cursor::i64)?.map(C::ReplyToChecklistTaskId))
            }
            field::REPLY_TO_POLL_OPTION_ID => {
                cold_set(cold, id, c.opt(Cursor::str)?.map(C::ReplyToPollOptionId))
            }
            field::VIA_BOT => cold_set(
                cold,
                id,
                c.opt(|c| User::decode(c).map(Box::new))?.map(C::ViaBot),
            ),
            field::GUEST_BOT_CALLER_USER => cold_set(
                cold,
                id,
                c.opt(|c| User::decode(c).map(Box::new))?
                    .map(C::GuestBotCallerUser),
            ),
            field::GUEST_BOT_CALLER_CHAT => cold_set(
                cold,
                id,
                c.opt(|c| Chat::decode(c).map(Box::new))?
                    .map(C::GuestBotCallerChat),
            ),
            field::EDIT_DATE => cold_set(cold, id, c.opt(Cursor::i64)?.map(C::EditDate)),
            field::HAS_PROTECTED_CONTENT => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::HasProtectedContent))
            }
            field::IS_FROM_OFFLINE => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::IsFromOffline))
            }
            field::IS_PAID_POST => cold_set(cold, id, c.opt(Cursor::bool)?.map(C::IsPaidPost)),
            field::MEDIA_GROUP_ID => cold_set(cold, id, c.opt(Cursor::str)?.map(C::MediaGroupId)),
            field::AUTHOR_SIGNATURE => {
                cold_set(cold, id, c.opt(Cursor::str)?.map(C::AuthorSignature))
            }
            field::PAID_STAR_COUNT => cold_set(cold, id, c.opt(Cursor::i64)?.map(C::PaidStarCount)),
            field::LINK_PREVIEW_OPTIONS => cold_set(
                cold,
                id,
                c.opt(|c| LinkPreviewOptions::decode(c).map(Box::new))?
                    .map(C::LinkPreviewOptions),
            ),
            field::EFFECT_ID => cold_set(cold, id, c.opt(Cursor::str)?.map(C::EffectId)),
            field::SHOW_CAPTION_ABOVE_MEDIA => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::ShowCaptionAboveMedia))
            }
            field::HAS_MEDIA_SPOILER => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::HasMediaSpoiler))
            }
            field::NEW_CHAT_MEMBERS => cold_set(
                cold,
                id,
                c.opt(|c| c.list(User::decode))?.map(C::NewChatMembers),
            ),
            field::LEFT_CHAT_MEMBER => cold_set(
                cold,
                id,
                c.opt(|c| User::decode(c).map(Box::new))?
                    .map(C::LeftChatMember),
            ),
            field::NEW_CHAT_TITLE => cold_set(cold, id, c.opt(Cursor::str)?.map(C::NewChatTitle)),
            field::NEW_CHAT_PHOTO => cold_set(
                cold,
                id,
                c.opt(|c| c.list(PhotoSize::decode))?.map(C::NewChatPhoto),
            ),
            field::DELETE_CHAT_PHOTO => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::DeleteChatPhoto))
            }
            field::GROUP_CHAT_CREATED => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::GroupChatCreated))
            }
            field::SUPERGROUP_CHAT_CREATED => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::SupergroupChatCreated))
            }
            field::CHANNEL_CHAT_CREATED => {
                cold_set(cold, id, c.opt(Cursor::bool)?.map(C::ChannelChatCreated))
            }
            field::MIGRATE_TO_CHAT_ID => {
                cold_set(cold, id, c.opt(Cursor::i64)?.map(C::MigrateToChatId))
            }
            field::MIGRATE_FROM_CHAT_ID => {
                cold_set(cold, id, c.opt(Cursor::i64)?.map(C::MigrateFromChatId))
            }
            field::PINNED_MESSAGE => cold_set(
                cold,
                id,
                c.opt(|c| MaybeInaccessibleMessage::decode(c).map(Box::new))?
                    .map(C::PinnedMessage),
            ),
            field::CONNECTED_WEBSITE => {
                cold_set(cold, id, c.opt(Cursor::str)?.map(C::ConnectedWebsite))
            }
            field::RECEIVER_USER => cold_set(
                cold,
                id,
                c.opt(|c| User::decode(c).map(Box::new))?
                    .map(C::ReceiverUser),
            ),
            field::EPHEMERAL_MESSAGE_ID => {
                cold_set(cold, id, c.opt(Cursor::i64)?.map(C::EphemeralMessageId))
            }
            _ => cold_set(
                cold,
                id,
                c.opt(Cursor::opaque)?.map(|raw| C::Opaque(id, raw)),
            ),
        }
        Ok(())
    }

    fn finish(p: MessagePartial, meta: Meta<[u64; 2]>) -> DecodeResult<Self> {
        let message_id = required(p.message_id, "message_id", meta.span)?;
        let date = required(p.date, "date", meta.span)?;
        let chat = required(p.chat, "chat", meta.span)?;
        Ok(Self {
            meta,
            message_id,
            date,
            chat,
            message_thread_id: p.message_thread_id,
            from_user: p.from_user,
            reply_to_message: p.reply_to_message,
            text: p.text,
            entities: p.entities,
            photo: p.photo,
            caption: p.caption,
            caption_entities: p.caption_entities,
            reply_markup: p.reply_markup,
            cold: cold_finish(p.cold),
        })
    }
}

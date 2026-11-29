//! `Update.routing_keys()` (13 B14): what the router reads, in one call per update.

use jiter::Jiter;
use pyo3::prelude::*;
use pyo3::types::{PyString, PyTuple};

use super::types::chat_type;
use crate::decode::{Event, cold_get, event};
use crate::generated::types::{
    MESSAGE, Message, MessageCold, UPDATE, Update, UpdateCold, message_field as F,
};
use crate::generated::unions::MaybeInaccessibleMessage;

/// The routing keys of one update, frozen (E-09 consumes them). An event outside the spike set
/// (`edited_channel_post`, `business_message`, ...) sets `event_type` only.
#[pyclass(frozen, module = "aiogram.types", name = "RoutingKeys")]
pub(crate) struct RoutingKeys {
    /// the update type: the first event in Bot API table order, or the unknown key (B-04)
    #[pyo3(get)]
    event_type: Option<Py<PyString>>,
    /// `(prefix, name, mention, args)` as 3.x `Command.extract_command` splits `text`
    #[pyo3(get)]
    command: Option<Py<PyTuple>>,
    /// `text`, or `caption` when `text` is empty (3.x `Command`)
    #[pyo3(get)]
    text: Option<Py<PyString>>,
    #[pyo3(get)]
    callback_data: Option<Py<PyString>>,
    /// the chat of the message (of the callback's message)
    #[pyo3(get)]
    chat_type: Option<Py<PyString>>,
    /// 3.x `Message.content_type` of a message event
    #[pyo3(get)]
    content_kind: Option<Py<PyString>>,
}

/// The keys of `update` (`None`: it did not decode). `raw` is the update's buffer.
pub(crate) fn keys(py: Python<'_>, update: Option<(&Update, &[u8])>) -> PyResult<RoutingKeys> {
    let mut keys = RoutingKeys {
        event_type: None,
        command: None,
        text: None,
        callback_data: None,
        chat_type: None,
        content_kind: None,
    };
    let Some((update, raw)) = update else {
        return Ok(keys);
    };
    let new = |s: &str| Some(PyString::new(py, s).unbind());
    match event(&UPDATE, &update.cold, &update.meta, raw) {
        None => {}
        Some(Event::Unknown(unknown)) => {
            keys.event_type = unknown
                .key
                .slice(raw)
                .map(|key| PyString::new(py, &json_key(key)).unbind());
        }
        Some(Event::Known(name, cold)) => {
            keys.event_type = Some(PyString::intern(py, name).unbind());
            match cold {
                UpdateCold::Message(m)
                | UpdateCold::EditedMessage(m)
                | UpdateCold::ChannelPost(m) => {
                    let text = m
                        .text
                        .as_deref()
                        .filter(|t| !t.is_empty())
                        .or(m.caption.as_deref());
                    if let Some(text) = text {
                        keys.text = new(text);
                        if let Some((prefix, name, mention, args)) = extract_command(text) {
                            keys.command = Some(
                                PyTuple::new(py, [Some(prefix), Some(name), mention, args])?
                                    .unbind(),
                            );
                        }
                    }
                    keys.chat_type = Some(chat_type(py, &m.chat.r#type).unbind());
                    keys.content_kind = Some(PyString::intern(py, content_kind(m, raw)).unbind());
                }
                UpdateCold::CallbackQuery(q) => {
                    keys.callback_data = q.data.as_deref().and_then(new);
                    let chat = match &q.message {
                        Some(MaybeInaccessibleMessage::Message(m)) => Some(&m.chat),
                        Some(MaybeInaccessibleMessage::Inaccessible(m)) => Some(&m.chat),
                        _ => None,
                    };
                    keys.chat_type = chat.map(|c| chat_type(py, &c.r#type).unbind());
                }
                UpdateCold::Opaque(..) => {}
            }
        }
    }
    Ok(keys)
}

/// A key as sent (between the quotes, escapes not decoded) as the string it means. The decoder
/// already validated it, so the lossy copy is a fallback only.
fn json_key(key: &[u8]) -> String {
    let quoted = [b"\"", key, b"\""].concat();
    Jiter::new(&quoted)
        .next_str()
        .map_or_else(|_| String::from_utf8_lossy(key).into_owned(), str::to_owned)
}

/// Python's `str.isspace()`: Unicode `White_Space` plus U+001C..U+001F, which Python counts
/// (bidi class B / S) and Rust's `char::is_whitespace` does not.
fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// 3.x `Command.extract_command`: `text.split(maxsplit=1)`, then the first code point is the
/// prefix and the rest splits at the first `@`. `None` where 3.x raises (no non-space text).
pub(crate) fn extract_command(text: &str) -> Option<(&str, &str, Option<&str>, Option<&str>)> {
    let text = text.trim_start_matches(is_space);
    let (full, rest) = text.split_at(text.find(is_space).unwrap_or(text.len()));
    let args = rest.trim_start_matches(is_space);
    let first = full.chars().next()?;
    let (prefix, body) = full.split_at(first.len_utf8());
    let (name, mention) = match body.split_once('@') {
        Some((name, mention)) => (name, Some(mention).filter(|m| !m.is_empty())),
        None => (body, None),
    };
    Some((prefix, name, mention, Some(args).filter(|a| !a.is_empty())))
}

/// 3.x `Message.content_type`, in its order (not field order); `user_shared` is gone (4.0 reset).
// ponytail: hand-written spike table over the `Message` field ids; C-19 emits the real one
const CONTENT_KINDS: &[u16] = &[
    F::TEXT,
    F::AUDIO,
    F::ANIMATION,
    F::DOCUMENT,
    F::GAME,
    F::LIVE_PHOTO,
    F::PHOTO,
    F::STICKER,
    F::VIDEO,
    F::VIDEO_NOTE,
    F::VOICE,
    F::CHECKLIST,
    F::CONTACT,
    F::VENUE,
    F::LOCATION,
    F::NEW_CHAT_MEMBERS,
    F::LEFT_CHAT_MEMBER,
    F::CHAT_OWNER_LEFT,
    F::CHAT_OWNER_CHANGED,
    F::INVOICE,
    F::SUCCESSFUL_PAYMENT,
    F::USERS_SHARED,
    F::CONNECTED_WEBSITE,
    F::MIGRATE_FROM_CHAT_ID,
    F::MIGRATE_TO_CHAT_ID,
    F::PINNED_MESSAGE,
    F::NEW_CHAT_TITLE,
    F::NEW_CHAT_PHOTO,
    F::DELETE_CHAT_PHOTO,
    F::GROUP_CHAT_CREATED,
    F::SUPERGROUP_CHAT_CREATED,
    F::CHANNEL_CHAT_CREATED,
    F::PAID_MEDIA,
    F::PASSPORT_DATA,
    F::PROXIMITY_ALERT_TRIGGERED,
    F::POLL,
    F::DICE,
    F::MESSAGE_AUTO_DELETE_TIMER_CHANGED,
    F::FORUM_TOPIC_CREATED,
    F::FORUM_TOPIC_EDITED,
    F::FORUM_TOPIC_CLOSED,
    F::FORUM_TOPIC_REOPENED,
    F::GENERAL_FORUM_TOPIC_HIDDEN,
    F::GENERAL_FORUM_TOPIC_UNHIDDEN,
    F::GIVEAWAY_CREATED,
    F::GIVEAWAY,
    F::GIVEAWAY_COMPLETED,
    F::GIVEAWAY_WINNERS,
    F::VIDEO_CHAT_SCHEDULED,
    F::VIDEO_CHAT_STARTED,
    F::VIDEO_CHAT_ENDED,
    F::VIDEO_CHAT_PARTICIPANTS_INVITED,
    F::WEB_APP_DATA,
    F::CHAT_SHARED,
    F::STORY,
    F::WRITE_ACCESS_ALLOWED,
    F::CHAT_BACKGROUND_SET,
    F::BOOST_ADDED,
    F::CHECKLIST_TASKS_DONE,
    F::CHECKLIST_TASKS_ADDED,
    F::DIRECT_MESSAGE_PRICE_CHANGED,
    F::REFUNDED_PAYMENT,
    F::GIFT,
    F::UNIQUE_GIFT,
    F::GIFT_UPGRADE_SENT,
    F::PAID_MESSAGE_PRICE_CHANGED,
    F::SUGGESTED_POST_APPROVED,
    F::SUGGESTED_POST_APPROVAL_FAILED,
    F::SUGGESTED_POST_DECLINED,
    F::SUGGESTED_POST_PAID,
    F::SUGGESTED_POST_REFUNDED,
    F::MANAGED_BOT_CREATED,
    F::POLL_OPTION_ADDED,
    F::POLL_OPTION_DELETED,
    F::RICH_MESSAGE,
    F::COMMUNITY_CHAT_ADDED,
    F::COMMUNITY_CHAT_REMOVED,
    F::COMMUNITY_CHAT_JOINED,
    F::WIDGET,
    F::TON_WALLET_TRANSFER,
    F::PAID_MESSAGES_WAIVED,
];

/// The first kind whose field is truthy as 3.x reads it, else `"unknown"`. The kind is the
/// field's wire name (3.x `ContentType` values are).
fn content_kind(m: &Message, raw: &[u8]) -> &'static str {
    CONTENT_KINDS
        .iter()
        .find(|&&id| truthy(m, id, raw))
        .map_or("unknown", |&id| MESSAGE.wire(id))
}

fn truthy(m: &Message, id: u16, raw: &[u8]) -> bool {
    use MessageCold as C;
    match id {
        F::TEXT => m.text.as_deref().is_some_and(|t| !t.is_empty()),
        F::PHOTO => m.photo.as_deref().is_some_and(|p| !p.is_empty()),
        _ => match cold_get(&m.cold, id) {
            None => false,
            Some(C::NewChatMembers(v)) => !v.is_empty(),
            Some(C::NewChatPhoto(v)) => !v.is_empty(),
            Some(C::NewChatTitle(s) | C::ConnectedWebsite(s)) => !s.is_empty(),
            Some(C::MigrateToChatId(n) | C::MigrateFromChatId(n)) => *n != 0,
            Some(
                C::DeleteChatPhoto(b)
                | C::GroupChatCreated(b)
                | C::SupergroupChatCreated(b)
                | C::ChannelChatCreated(b),
            ) => *b,
            // a model (pydantic objects are truthy); an empty array would be falsy
            Some(C::Opaque(_, value)) => value.slice(raw) != Some(b"[]"),
            Some(_) => true,
        },
    }
}

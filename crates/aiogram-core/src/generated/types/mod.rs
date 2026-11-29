// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! The spike types (B-00 `gate.toml` `[types]`; C-18 emits them).

mod callback_query;
mod chat;
mod inaccessible_message;
mod inline_keyboard_button;
mod inline_keyboard_markup;
mod link_preview_options;
mod message;
mod message_entity;
mod message_origin_channel;
mod message_origin_chat;
mod message_origin_hidden_user;
mod message_origin_user;
mod photo_size;
mod reply_parameters;
mod text_quote;
mod update;
mod user;

pub(crate) use callback_query::{CALLBACK_QUERY, CallbackQuery};
pub(crate) use chat::{CHAT, Chat};
pub(crate) use inaccessible_message::{INACCESSIBLE_MESSAGE, InaccessibleMessage};
pub(crate) use inline_keyboard_button::{
    INLINE_KEYBOARD_BUTTON, InlineKeyboardButton, InlineKeyboardButtonCold,
};
pub(crate) use inline_keyboard_markup::{INLINE_KEYBOARD_MARKUP, InlineKeyboardMarkup};
pub(crate) use link_preview_options::{LINK_PREVIEW_OPTIONS, LinkPreviewOptions};
pub(crate) use message::{MESSAGE, Message, MessageCold, field as message_field};
pub(crate) use message_entity::{MESSAGE_ENTITY, MessageEntity, MessageEntityCold};
pub(crate) use message_origin_channel::{MESSAGE_ORIGIN_CHANNEL, MessageOriginChannel};
pub(crate) use message_origin_chat::{MESSAGE_ORIGIN_CHAT, MessageOriginChat};
pub(crate) use message_origin_hidden_user::{MESSAGE_ORIGIN_HIDDEN_USER, MessageOriginHiddenUser};
pub(crate) use message_origin_user::{MESSAGE_ORIGIN_USER, MessageOriginUser};
pub(crate) use photo_size::{PHOTO_SIZE, PhotoSize};
pub(crate) use reply_parameters::{REPLY_PARAMETERS, ReplyParameters};
pub(crate) use text_quote::{TEXT_QUOTE, TextQuote};
pub(crate) use update::{UPDATE, Update, UpdateCold, field as update_field};
pub(crate) use user::{USER, User};

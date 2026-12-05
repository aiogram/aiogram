// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! The B spike's Telegram types in the emitted shape (PD-30): data and trait impls over the
//! decode runtime (`crate::decode`), no per-type logic. Not wired into `aiogram.types` (PD-03).
// not wired (PD-03): fields no test reads are still part of the shape B-05 reads
#![allow(dead_code, unused_imports)]

pub(crate) mod enums;
pub(crate) mod methods;
pub(crate) mod types;
pub(crate) mod unions;

use crate::decode::Table;

/// Every field table, by type name (reserved-name and table checks, C-21).
pub(crate) static TABLES: &[(&str, &Table)] = &[
    ("Update", &types::UPDATE),
    ("Message", &types::MESSAGE),
    ("User", &types::USER),
    ("Chat", &types::CHAT),
    ("MessageEntity", &types::MESSAGE_ENTITY),
    ("PhotoSize", &types::PHOTO_SIZE),
    ("TextQuote", &types::TEXT_QUOTE),
    ("InlineKeyboardMarkup", &types::INLINE_KEYBOARD_MARKUP),
    ("InlineKeyboardButton", &types::INLINE_KEYBOARD_BUTTON),
    ("CallbackQuery", &types::CALLBACK_QUERY),
    ("InaccessibleMessage", &types::INACCESSIBLE_MESSAGE),
    ("MessageOriginUser", &types::MESSAGE_ORIGIN_USER),
    (
        "MessageOriginHiddenUser",
        &types::MESSAGE_ORIGIN_HIDDEN_USER,
    ),
    ("MessageOriginChat", &types::MESSAGE_ORIGIN_CHAT),
    ("MessageOriginChannel", &types::MESSAGE_ORIGIN_CHANNEL),
    ("LinkPreviewOptions", &types::LINK_PREVIEW_OPTIONS),
    ("ReplyParameters", &types::REPLY_PARAMETERS),
    ("MessageOriginCommon", &unions::MESSAGE_ORIGIN_COMMON),
];

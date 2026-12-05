// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `sendMessage`. Parameters: the current Bot API set; the deprecated ones 3.x keeps
//! (`reply_to_message_id`, `allow_sending_without_reply`, `disable_web_page_preview`,
//! `receiver_user_id`, `callback_query_id`) are gone with the ledger reset (11 §1).

use crate::methods::{MethodTable, P, Param, method};
use crate::views::types::{
    INLINE_KEYBOARD_MARKUP_MODEL, LINK_PREVIEW_OPTIONS_MODEL, MESSAGE_ENTITY_MODEL,
    REPLY_PARAMETERS_MODEL,
};

pub(crate) static SEND_MESSAGE: MethodTable = MethodTable {
    api: "sendMessage",
    class: "SendMessage",
    params: &[
        Param {
            name: "chat_id",
            kind: P::ChatId,
            ..Param::OPTIONAL
        },
        Param {
            name: "text",
            kind: P::Display,
            required: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "business_connection_id",
            kind: P::Str,
            ..Param::OPTIONAL
        },
        Param {
            name: "message_thread_id",
            kind: P::Int,
            ..Param::OPTIONAL
        },
        Param {
            name: "direct_messages_topic_id",
            kind: P::Int,
            ..Param::OPTIONAL
        },
        Param {
            name: "parse_mode",
            kind: P::Str,
            default: Some("parse_mode"),
            ..Param::OPTIONAL
        },
        Param {
            name: "entities",
            kind: P::List(&MESSAGE_ENTITY_MODEL),
            json: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "link_preview_options",
            kind: P::Obj(&LINK_PREVIEW_OPTIONS_MODEL),
            default: Some("link_preview"),
            json: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "disable_notification",
            kind: P::Bool,
            ..Param::OPTIONAL
        },
        Param {
            name: "protect_content",
            kind: P::Bool,
            default: Some("protect_content"),
            ..Param::OPTIONAL
        },
        Param {
            name: "allow_paid_broadcast",
            kind: P::Bool,
            ..Param::OPTIONAL
        },
        Param {
            name: "message_effect_id",
            kind: P::Str,
            ..Param::OPTIONAL
        },
        Param {
            name: "suggested_post_parameters",
            kind: P::Generic,
            json: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "reply_parameters",
            kind: P::Obj(&REPLY_PARAMETERS_MODEL),
            json: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "reply_markup",
            kind: P::Union(&INLINE_KEYBOARD_MARKUP_MODEL, "inline_keyboard"),
            json: true,
            ..Param::OPTIONAL
        },
        Param {
            name: "ephemeral_message_parameters",
            kind: P::Generic,
            json: true,
            ..Param::OPTIONAL
        },
    ],
};

method!(
    SendMessage,
    SEND_MESSAGE,
    "SendMessage",
    sig = "(*, chat_id=None, text, business_connection_id=None, message_thread_id=None, \
           direct_messages_topic_id=None, parse_mode=..., entities=None, \
           link_preview_options=..., disable_notification=None, protect_content=..., \
           allow_paid_broadcast=None, message_effect_id=None, suggested_post_parameters=None, \
           reply_parameters=None, reply_markup=None, ephemeral_message_parameters=None)",
    {
        chat_id = 0,
        text = 1,
        business_connection_id = 2,
        message_thread_id = 3,
        direct_messages_topic_id = 4,
        parse_mode = 5,
        entities = 6,
        link_preview_options = 7,
        disable_notification = 8,
        protect_content = 9,
        allow_paid_broadcast = 10,
        message_effect_id = 11,
        suggested_post_parameters = 12,
        reply_parameters = 13,
        reply_markup = 14,
        ephemeral_message_parameters = 15,
    }
);

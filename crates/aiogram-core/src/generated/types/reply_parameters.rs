// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `ReplyParameters`: Bot API 10.5, `.butcher/types/ReplyParameters/entity.json` at 2a678e8e.

use crate::decode::{ChatId, Cursor, Decode, DecodeResult, Field, Kind, Meta, Raw, Table};
use crate::generated::types::MessageEntity;

#[derive(Debug)]
pub(crate) struct ReplyParameters {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) message_id: Option<i64>,
    pub(crate) chat_id: Option<ChatId>,
    pub(crate) allow_sending_without_reply: Option<bool>,
    pub(crate) quote: Option<Box<str>>,
    pub(crate) quote_parse_mode: Option<Box<str>>,
    pub(crate) quote_entities: Option<Box<[MessageEntity]>>,
    pub(crate) quote_position: Option<i32>,
    pub(crate) checklist_task_id: Option<i64>,
    pub(crate) poll_option_id: Option<Box<str>>,
    pub(crate) ephemeral_message_id: Option<i64>,
    pub(crate) quote_rich_texts: Option<Raw>,
}

#[derive(Default)]
pub(crate) struct ReplyParametersPartial {
    message_id: Option<i64>,
    chat_id: Option<ChatId>,
    allow_sending_without_reply: Option<bool>,
    quote: Option<Box<str>>,
    quote_parse_mode: Option<Box<str>>,
    quote_entities: Option<Box<[MessageEntity]>>,
    quote_position: Option<i32>,
    checklist_task_id: Option<i64>,
    poll_option_id: Option<Box<str>>,
    ephemeral_message_id: Option<i64>,
    quote_rich_texts: Option<Raw>,
}

pub(crate) static REPLY_PARAMETERS: Table = Table {
    fields: &[
        Field::new("message_id", Kind::I64, false, false),
        Field::new("chat_id", Kind::ChatId, false, false),
        Field::new("allow_sending_without_reply", Kind::Bool, false, false),
        Field::new("quote", Kind::Str, false, false),
        Field::new("quote_parse_mode", Kind::Str, false, false),
        Field::new("quote_entities", Kind::Array, false, false),
        Field::new("quote_position", Kind::I32, false, false),
        Field::new("checklist_task_id", Kind::I64, false, false),
        Field::new("poll_option_id", Kind::Str, false, false),
        Field::new("ephemeral_message_id", Kind::I64, false, false),
        Field::new("quote_rich_texts", Kind::Opaque, false, false),
    ],
    keys: &[
        ("allow_sending_without_reply", 2),
        ("chat_id", 1),
        ("checklist_task_id", 7),
        ("ephemeral_message_id", 9),
        ("message_id", 0),
        ("poll_option_id", 8),
        ("quote", 3),
        ("quote_entities", 5),
        ("quote_parse_mode", 4),
        ("quote_position", 6),
        ("quote_rich_texts", 10),
    ],
};

impl Decode for ReplyParameters {
    const TABLE: &'static Table = &REPLY_PARAMETERS;
    type Partial = ReplyParametersPartial;
    type Bits = [u64; 1];

    fn set(p: &mut ReplyParametersPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.message_id = c.opt(Cursor::i64)?,
            1 => p.chat_id = c.opt(Cursor::chat_id)?,
            2 => p.allow_sending_without_reply = c.opt(Cursor::bool)?,
            3 => p.quote = c.opt(Cursor::str)?,
            4 => p.quote_parse_mode = c.opt(Cursor::str)?,
            5 => p.quote_entities = c.opt(|c| c.list(MessageEntity::decode))?,
            6 => p.quote_position = c.opt(Cursor::i32)?,
            7 => p.checklist_task_id = c.opt(Cursor::i64)?,
            8 => p.poll_option_id = c.opt(Cursor::str)?,
            9 => p.ephemeral_message_id = c.opt(Cursor::i64)?,
            _ => p.quote_rich_texts = c.opt(Cursor::opaque)?,
        }
        Ok(())
    }

    fn finish(p: ReplyParametersPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        Ok(Self {
            meta,
            message_id: p.message_id,
            chat_id: p.chat_id,
            allow_sending_without_reply: p.allow_sending_without_reply,
            quote: p.quote,
            quote_parse_mode: p.quote_parse_mode,
            quote_entities: p.quote_entities,
            quote_position: p.quote_position,
            checklist_task_id: p.checklist_task_id,
            poll_option_id: p.poll_option_id,
            ephemeral_message_id: p.ephemeral_message_id,
            quote_rich_texts: p.quote_rich_texts,
        })
    }
}

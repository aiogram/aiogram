// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageOriginChannel`: Bot API 10.5, `.butcher/types/MessageOriginChannel/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, UnixTime, required};
use crate::generated::types::Chat;

#[derive(Debug)]
pub(crate) struct MessageOriginChannel {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) date: UnixTime,
    pub(crate) chat: Chat,
    pub(crate) message_id: i64,
    pub(crate) author_signature: Option<Box<str>>,
}

#[derive(Default)]
pub(crate) struct MessageOriginChannelPartial {
    date: Option<UnixTime>,
    chat: Option<Chat>,
    message_id: Option<i64>,
    author_signature: Option<Box<str>>,
}

pub(crate) static MESSAGE_ORIGIN_CHANNEL: Table = Table {
    fields: &[
        Field::new("type", Kind::Tag, false, false),
        Field::new("date", Kind::UnixTime, true, false),
        Field::new("chat", Kind::Object, true, false),
        Field::new("message_id", Kind::I64, true, false),
        Field::new("author_signature", Kind::Str, false, false),
    ],
    keys: &[
        ("author_signature", 4),
        ("chat", 2),
        ("date", 1),
        ("message_id", 3),
        ("type", 0),
    ],
};

impl Decode for MessageOriginChannel {
    const TABLE: &'static Table = &MESSAGE_ORIGIN_CHANNEL;
    type Partial = MessageOriginChannelPartial;
    type Bits = [u64; 1];

    fn set(p: &mut MessageOriginChannelPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            // the tag: a constant of the variant
            0 => drop(c.opaque()?),
            1 => p.date = c.opt(Cursor::time)?,
            2 => p.chat = c.opt(Chat::decode)?,
            3 => p.message_id = c.opt(Cursor::i64)?,
            _ => p.author_signature = c.opt(Cursor::str)?,
        }
        Ok(())
    }

    fn finish(p: MessageOriginChannelPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let date = required(p.date, "date", meta.span)?;
        let chat = required(p.chat, "chat", meta.span)?;
        let message_id = required(p.message_id, "message_id", meta.span)?;
        Ok(Self {
            meta,
            date,
            chat,
            message_id,
            author_signature: p.author_signature,
        })
    }
}

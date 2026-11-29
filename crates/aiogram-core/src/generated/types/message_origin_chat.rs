// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageOriginChat`: Bot API 10.5, `.butcher/types/MessageOriginChat/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, UnixTime, required};
use crate::generated::types::Chat;

#[derive(Debug)]
pub(crate) struct MessageOriginChat {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) date: UnixTime,
    pub(crate) sender_chat: Chat,
    pub(crate) author_signature: Option<Box<str>>,
}

#[derive(Default)]
pub(crate) struct MessageOriginChatPartial {
    date: Option<UnixTime>,
    sender_chat: Option<Chat>,
    author_signature: Option<Box<str>>,
}

pub(crate) static MESSAGE_ORIGIN_CHAT: Table = Table {
    fields: &[
        Field::new("type", Kind::Tag, false, false),
        Field::new("date", Kind::UnixTime, true, false),
        Field::new("sender_chat", Kind::Object, true, false),
        Field::new("author_signature", Kind::Str, false, false),
    ],
    keys: &[
        ("author_signature", 3),
        ("date", 1),
        ("sender_chat", 2),
        ("type", 0),
    ],
};

impl Decode for MessageOriginChat {
    const TABLE: &'static Table = &MESSAGE_ORIGIN_CHAT;
    type Partial = MessageOriginChatPartial;
    type Bits = [u64; 1];

    fn set(p: &mut MessageOriginChatPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            // the tag: a constant of the variant
            0 => drop(c.opaque()?),
            1 => p.date = c.opt(Cursor::time)?,
            2 => p.sender_chat = c.opt(Chat::decode)?,
            _ => p.author_signature = c.opt(Cursor::str)?,
        }
        Ok(())
    }

    fn finish(p: MessageOriginChatPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let date = required(p.date, "date", meta.span)?;
        let sender_chat = required(p.sender_chat, "sender_chat", meta.span)?;
        Ok(Self {
            meta,
            date,
            sender_chat,
            author_signature: p.author_signature,
        })
    }
}

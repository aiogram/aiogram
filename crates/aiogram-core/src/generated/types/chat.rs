// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `Chat`: Bot API 10.5, `.butcher/types/Chat/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, WireEnum, required};
use crate::generated::enums::ChatType;

#[derive(Debug)]
pub(crate) struct Chat {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) id: i64,
    pub(crate) r#type: ChatType,
    pub(crate) title: Option<Box<str>>,
    pub(crate) username: Option<Box<str>>,
    pub(crate) first_name: Option<Box<str>>,
    pub(crate) last_name: Option<Box<str>>,
    pub(crate) is_forum: Option<bool>,
    pub(crate) is_direct_messages: Option<bool>,
}

#[derive(Default)]
pub(crate) struct ChatPartial {
    id: Option<i64>,
    r#type: Option<ChatType>,
    title: Option<Box<str>>,
    username: Option<Box<str>>,
    first_name: Option<Box<str>>,
    last_name: Option<Box<str>>,
    is_forum: Option<bool>,
    is_direct_messages: Option<bool>,
}

pub(crate) static CHAT: Table = Table {
    fields: &[
        Field::new("id", Kind::I64, true, false),
        Field::new("type", Kind::Enum, true, false),
        Field::new("title", Kind::Str, false, false),
        Field::new("username", Kind::Str, false, false),
        Field::new("first_name", Kind::Str, false, false),
        Field::new("last_name", Kind::Str, false, false),
        Field::new("is_forum", Kind::Bool, false, false),
        Field::new("is_direct_messages", Kind::Bool, false, false),
    ],
    keys: &[
        ("first_name", 4),
        ("id", 0),
        ("is_direct_messages", 7),
        ("is_forum", 6),
        ("last_name", 5),
        ("title", 2),
        ("type", 1),
        ("username", 3),
    ],
};

impl Decode for Chat {
    const TABLE: &'static Table = &CHAT;
    type Partial = ChatPartial;
    type Bits = [u64; 1];

    fn set(p: &mut ChatPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.id = c.opt(Cursor::i64)?,
            1 => p.r#type = c.opt(ChatType::read)?,
            2 => p.title = c.opt(Cursor::str)?,
            3 => p.username = c.opt(Cursor::str)?,
            4 => p.first_name = c.opt(Cursor::str)?,
            5 => p.last_name = c.opt(Cursor::str)?,
            6 => p.is_forum = c.opt(Cursor::bool)?,
            _ => p.is_direct_messages = c.opt(Cursor::bool)?,
        }
        Ok(())
    }

    fn finish(p: ChatPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let id = required(p.id, "id", meta.span)?;
        let r#type = required(p.r#type, "type", meta.span)?;
        Ok(Self {
            meta,
            id,
            r#type,
            title: p.title,
            username: p.username,
            first_name: p.first_name,
            last_name: p.last_name,
            is_forum: p.is_forum,
            is_direct_messages: p.is_direct_messages,
        })
    }
}

// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageEntity`: Bot API 10.5, `.butcher/types/MessageEntity/entity.json` at 2a678e8e.
//! Hot: `type`, `offset`, `length`; the other fields are in a boxed cold struct.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, WireEnum, required};
use crate::generated::enums::MessageEntityType;
use crate::generated::types::User;

#[derive(Debug)]
pub(crate) struct MessageEntity {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) r#type: MessageEntityType,
    pub(crate) offset: i32,
    pub(crate) length: i32,
    pub(crate) cold: Option<Box<MessageEntityCold>>,
}

#[derive(Debug)]
pub(crate) struct MessageEntityCold {
    pub(crate) url: Option<Box<str>>,
    pub(crate) user: Option<User>,
    pub(crate) language: Option<Box<str>>,
    pub(crate) custom_emoji_id: Option<Box<str>>,
    pub(crate) unix_time: Option<i64>,
    pub(crate) date_time_format: Option<Box<str>>,
}

#[derive(Default)]
pub(crate) struct MessageEntityPartial {
    r#type: Option<MessageEntityType>,
    offset: Option<i32>,
    length: Option<i32>,
    url: Option<Box<str>>,
    user: Option<User>,
    language: Option<Box<str>>,
    custom_emoji_id: Option<Box<str>>,
    unix_time: Option<i64>,
    date_time_format: Option<Box<str>>,
}

pub(crate) static MESSAGE_ENTITY: Table = Table {
    fields: &[
        Field::new("type", Kind::Enum, true, false),
        Field::new("offset", Kind::I32, true, false),
        Field::new("length", Kind::I32, true, false),
        Field::new("url", Kind::Str, false, true),
        Field::new("user", Kind::Object, false, true),
        Field::new("language", Kind::Str, false, true),
        Field::new("custom_emoji_id", Kind::Str, false, true),
        Field::new("unix_time", Kind::I64, false, true),
        Field::new("date_time_format", Kind::Str, false, true),
    ],
    keys: &[
        ("custom_emoji_id", 6),
        ("date_time_format", 8),
        ("language", 5),
        ("length", 2),
        ("offset", 1),
        ("type", 0),
        ("unix_time", 7),
        ("url", 3),
        ("user", 4),
    ],
};

impl Decode for MessageEntity {
    const TABLE: &'static Table = &MESSAGE_ENTITY;
    type Partial = MessageEntityPartial;
    type Bits = [u64; 1];

    fn set(p: &mut MessageEntityPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.r#type = c.opt(MessageEntityType::read)?,
            1 => p.offset = c.opt(Cursor::i32)?,
            2 => p.length = c.opt(Cursor::i32)?,
            3 => p.url = c.opt(Cursor::str)?,
            4 => p.user = c.opt(User::decode)?,
            5 => p.language = c.opt(Cursor::str)?,
            6 => p.custom_emoji_id = c.opt(Cursor::str)?,
            7 => p.unix_time = c.opt(Cursor::i64)?,
            _ => p.date_time_format = c.opt(Cursor::str)?,
        }
        Ok(())
    }

    fn finish(p: MessageEntityPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let r#type = required(p.r#type, "type", meta.span)?;
        let offset = required(p.offset, "offset", meta.span)?;
        let length = required(p.length, "length", meta.span)?;
        let cold = if p.url.is_some()
            || p.user.is_some()
            || p.language.is_some()
            || p.custom_emoji_id.is_some()
            || p.unix_time.is_some()
            || p.date_time_format.is_some()
        {
            Some(Box::new(MessageEntityCold {
                url: p.url,
                user: p.user,
                language: p.language,
                custom_emoji_id: p.custom_emoji_id,
                unix_time: p.unix_time,
                date_time_format: p.date_time_format,
            }))
        } else {
            None
        };
        Ok(Self {
            meta,
            r#type,
            offset,
            length,
            cold,
        })
    }
}

// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `User`: Bot API 10.5, `.butcher/types/User/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, IStr, Kind, Meta, Table, required};

#[derive(Debug)]
pub(crate) struct User {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) id: i64,
    pub(crate) is_bot: bool,
    pub(crate) first_name: Box<str>,
    pub(crate) last_name: Option<Box<str>>,
    pub(crate) username: Option<Box<str>>,
    pub(crate) language_code: Option<IStr>,
    pub(crate) is_premium: Option<bool>,
    pub(crate) added_to_attachment_menu: Option<bool>,
}

#[derive(Default)]
pub(crate) struct UserPartial {
    id: Option<i64>,
    is_bot: Option<bool>,
    first_name: Option<Box<str>>,
    last_name: Option<Box<str>>,
    username: Option<Box<str>>,
    language_code: Option<IStr>,
    is_premium: Option<bool>,
    added_to_attachment_menu: Option<bool>,
}

pub(crate) static USER: Table = Table {
    fields: &[
        Field::new("id", Kind::I64, true, false),
        Field::new("is_bot", Kind::Bool, true, false),
        Field::new("first_name", Kind::Str, true, false),
        Field::new("last_name", Kind::Str, false, false),
        Field::new("username", Kind::Str, false, false),
        Field::new("language_code", Kind::IStr, false, false),
        Field::new("is_premium", Kind::Bool, false, false),
        Field::new("added_to_attachment_menu", Kind::Bool, false, false),
    ],
    keys: &[
        ("added_to_attachment_menu", 7),
        ("first_name", 2),
        ("id", 0),
        ("is_bot", 1),
        ("is_premium", 6),
        ("language_code", 5),
        ("last_name", 3),
        ("username", 4),
    ],
};

impl Decode for User {
    const TABLE: &'static Table = &USER;
    type Partial = UserPartial;
    type Bits = [u64; 1];

    fn set(p: &mut UserPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.id = c.opt(Cursor::i64)?,
            1 => p.is_bot = c.opt(Cursor::bool)?,
            2 => p.first_name = c.opt(Cursor::str)?,
            3 => p.last_name = c.opt(Cursor::str)?,
            4 => p.username = c.opt(Cursor::str)?,
            5 => p.language_code = c.opt(Cursor::istr)?,
            6 => p.is_premium = c.opt(Cursor::bool)?,
            _ => p.added_to_attachment_menu = c.opt(Cursor::bool)?,
        }
        Ok(())
    }

    fn finish(p: UserPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let id = required(p.id, "id", meta.span)?;
        let is_bot = required(p.is_bot, "is_bot", meta.span)?;
        let first_name = required(p.first_name, "first_name", meta.span)?;
        Ok(Self {
            meta,
            id,
            is_bot,
            first_name,
            last_name: p.last_name,
            username: p.username,
            language_code: p.language_code,
            is_premium: p.is_premium,
            added_to_attachment_menu: p.added_to_attachment_menu,
        })
    }
}

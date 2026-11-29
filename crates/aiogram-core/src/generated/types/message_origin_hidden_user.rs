// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageOriginHiddenUser`: Bot API 10.5,
//! `.butcher/types/MessageOriginHiddenUser/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, UnixTime, required};

#[derive(Debug)]
pub(crate) struct MessageOriginHiddenUser {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) date: UnixTime,
    pub(crate) sender_user_name: Box<str>,
}

#[derive(Default)]
pub(crate) struct MessageOriginHiddenUserPartial {
    date: Option<UnixTime>,
    sender_user_name: Option<Box<str>>,
}

pub(crate) static MESSAGE_ORIGIN_HIDDEN_USER: Table = Table {
    fields: &[
        Field::new("type", Kind::Tag, false, false),
        Field::new("date", Kind::UnixTime, true, false),
        Field::new("sender_user_name", Kind::Str, true, false),
    ],
    keys: &[("date", 1), ("sender_user_name", 2), ("type", 0)],
};

impl Decode for MessageOriginHiddenUser {
    const TABLE: &'static Table = &MESSAGE_ORIGIN_HIDDEN_USER;
    type Partial = MessageOriginHiddenUserPartial;
    type Bits = [u64; 1];

    fn set(
        p: &mut MessageOriginHiddenUserPartial,
        id: u16,
        c: &mut Cursor<'_>,
    ) -> DecodeResult<()> {
        match id {
            // the tag: a constant of the variant
            0 => drop(c.opaque()?),
            1 => p.date = c.opt(Cursor::time)?,
            _ => p.sender_user_name = c.opt(Cursor::str)?,
        }
        Ok(())
    }

    fn finish(p: MessageOriginHiddenUserPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let date = required(p.date, "date", meta.span)?;
        let sender_user_name = required(p.sender_user_name, "sender_user_name", meta.span)?;
        Ok(Self {
            meta,
            date,
            sender_user_name,
        })
    }
}

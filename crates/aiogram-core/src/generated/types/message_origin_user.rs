// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageOriginUser`: Bot API 10.5, `.butcher/types/MessageOriginUser/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, UnixTime, required};
use crate::generated::types::User;

#[derive(Debug)]
pub(crate) struct MessageOriginUser {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) date: UnixTime,
    pub(crate) sender_user: User,
}

#[derive(Default)]
pub(crate) struct MessageOriginUserPartial {
    date: Option<UnixTime>,
    sender_user: Option<User>,
}

pub(crate) static MESSAGE_ORIGIN_USER: Table = Table {
    fields: &[
        Field::new("type", Kind::Tag, false, false),
        Field::new("date", Kind::UnixTime, true, false),
        Field::new("sender_user", Kind::Object, true, false),
    ],
    keys: &[("date", 1), ("sender_user", 2), ("type", 0)],
};

impl Decode for MessageOriginUser {
    const TABLE: &'static Table = &MESSAGE_ORIGIN_USER;
    type Partial = MessageOriginUserPartial;
    type Bits = [u64; 1];

    fn set(p: &mut MessageOriginUserPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            // the tag: a constant of the variant
            0 => drop(c.opaque()?),
            1 => p.date = c.opt(Cursor::time)?,
            _ => p.sender_user = c.opt(User::decode)?,
        }
        Ok(())
    }

    fn finish(p: MessageOriginUserPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let date = required(p.date, "date", meta.span)?;
        let sender_user = required(p.sender_user, "sender_user", meta.span)?;
        Ok(Self {
            meta,
            date,
            sender_user,
        })
    }
}

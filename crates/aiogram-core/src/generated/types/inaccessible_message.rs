// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `InaccessibleMessage`: Bot API 10.5, `.butcher/types/InaccessibleMessage/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, required};
use crate::generated::types::Chat;

#[derive(Debug)]
pub(crate) struct InaccessibleMessage {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) chat: Chat,
    pub(crate) message_id: i64,
    pub(crate) date: i64,
}

#[derive(Default)]
pub(crate) struct InaccessibleMessagePartial {
    chat: Option<Chat>,
    message_id: Option<i64>,
    date: Option<i64>,
}

pub(crate) static INACCESSIBLE_MESSAGE: Table = Table {
    fields: &[
        Field::new("chat", Kind::Object, true, false),
        Field::new("message_id", Kind::I64, true, false),
        Field::new("date", Kind::I64, true, false),
    ],
    keys: &[("chat", 0), ("date", 2), ("message_id", 1)],
};

impl Decode for InaccessibleMessage {
    const TABLE: &'static Table = &INACCESSIBLE_MESSAGE;
    type Partial = InaccessibleMessagePartial;
    type Bits = [u64; 1];

    fn set(p: &mut InaccessibleMessagePartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.chat = c.opt(Chat::decode)?,
            1 => p.message_id = c.opt(Cursor::i64)?,
            _ => p.date = c.opt(Cursor::i64)?,
        }
        Ok(())
    }

    fn finish(p: InaccessibleMessagePartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let chat = required(p.chat, "chat", meta.span)?;
        let message_id = required(p.message_id, "message_id", meta.span)?;
        let date = required(p.date, "date", meta.span)?;
        Ok(Self {
            meta,
            chat,
            message_id,
            date,
        })
    }
}

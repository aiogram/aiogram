// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `CallbackQuery`: Bot API 10.5, `.butcher/types/CallbackQuery/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, Union, required};
use crate::generated::types::User;
use crate::generated::unions::MaybeInaccessibleMessage;

#[derive(Debug)]
pub(crate) struct CallbackQuery {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) id: Box<str>,
    pub(crate) from_user: User,
    pub(crate) chat_instance: Box<str>,
    pub(crate) message: Option<MaybeInaccessibleMessage>,
    pub(crate) inline_message_id: Option<Box<str>>,
    pub(crate) data: Option<Box<str>>,
    pub(crate) game_short_name: Option<Box<str>>,
}

#[derive(Default)]
pub(crate) struct CallbackQueryPartial {
    id: Option<Box<str>>,
    from_user: Option<User>,
    chat_instance: Option<Box<str>>,
    message: Option<MaybeInaccessibleMessage>,
    inline_message_id: Option<Box<str>>,
    data: Option<Box<str>>,
    game_short_name: Option<Box<str>>,
}

pub(crate) static CALLBACK_QUERY: Table = Table {
    fields: &[
        Field::new("id", Kind::Str, true, false),
        Field::new("from", Kind::Object, true, false),
        Field::new("chat_instance", Kind::Str, true, false),
        Field::new("message", Kind::Object, false, false),
        Field::new("inline_message_id", Kind::Str, false, false),
        Field::new("data", Kind::Str, false, false),
        Field::new("game_short_name", Kind::Str, false, false),
    ],
    keys: &[
        ("chat_instance", 2),
        ("data", 5),
        ("from", 1),
        ("from_user", 1),
        ("game_short_name", 6),
        ("id", 0),
        ("inline_message_id", 4),
        ("message", 3),
    ],
};

impl Decode for CallbackQuery {
    const TABLE: &'static Table = &CALLBACK_QUERY;
    type Partial = CallbackQueryPartial;
    type Bits = [u64; 1];

    fn set(p: &mut CallbackQueryPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.id = c.opt(Cursor::str)?,
            1 => p.from_user = c.opt(User::decode)?,
            2 => p.chat_instance = c.opt(Cursor::str)?,
            3 => p.message = c.opt(MaybeInaccessibleMessage::decode)?,
            4 => p.inline_message_id = c.opt(Cursor::str)?,
            5 => p.data = c.opt(Cursor::str)?,
            _ => p.game_short_name = c.opt(Cursor::str)?,
        }
        Ok(())
    }

    fn finish(p: CallbackQueryPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let id = required(p.id, "id", meta.span)?;
        let from_user = required(p.from_user, "from", meta.span)?;
        let chat_instance = required(p.chat_instance, "chat_instance", meta.span)?;
        Ok(Self {
            meta,
            id,
            from_user,
            chat_instance,
            message: p.message,
            inline_message_id: p.inline_message_id,
            data: p.data,
            game_short_name: p.game_short_name,
        })
    }
}

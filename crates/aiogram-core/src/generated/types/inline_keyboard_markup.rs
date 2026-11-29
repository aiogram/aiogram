// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `InlineKeyboardMarkup`: Bot API 10.5, `.butcher/types/InlineKeyboardMarkup/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, required};
use crate::generated::types::InlineKeyboardButton;

#[derive(Debug)]
pub(crate) struct InlineKeyboardMarkup {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) inline_keyboard: Box<[Box<[InlineKeyboardButton]>]>,
    pub(crate) force_reply: Option<bool>,
}

#[derive(Default)]
pub(crate) struct InlineKeyboardMarkupPartial {
    inline_keyboard: Option<Box<[Box<[InlineKeyboardButton]>]>>,
    force_reply: Option<bool>,
}

pub(crate) static INLINE_KEYBOARD_MARKUP: Table = Table {
    fields: &[
        Field::new("inline_keyboard", Kind::Array, true, false),
        Field::new("force_reply", Kind::Bool, false, false),
    ],
    keys: &[("force_reply", 1), ("inline_keyboard", 0)],
};

impl Decode for InlineKeyboardMarkup {
    const TABLE: &'static Table = &INLINE_KEYBOARD_MARKUP;
    type Partial = InlineKeyboardMarkupPartial;
    type Bits = [u64; 1];

    fn set(p: &mut InlineKeyboardMarkupPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.inline_keyboard = c.opt(|c| c.list(|c| c.list(InlineKeyboardButton::decode)))?,
            _ => p.force_reply = c.opt(Cursor::bool)?,
        }
        Ok(())
    }

    fn finish(p: InlineKeyboardMarkupPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let inline_keyboard = required(p.inline_keyboard, "inline_keyboard", meta.span)?;
        Ok(Self {
            meta,
            inline_keyboard,
            force_reply: p.force_reply,
        })
    }
}

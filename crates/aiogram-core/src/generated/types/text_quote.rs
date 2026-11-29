// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `TextQuote`: Bot API 10.5, `.butcher/types/TextQuote/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Raw, Table, required};
use crate::generated::types::MessageEntity;

#[derive(Debug)]
pub(crate) struct TextQuote {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) text: Box<str>,
    pub(crate) position: i32,
    pub(crate) entities: Option<Box<[MessageEntity]>>,
    pub(crate) is_manual: Option<bool>,
    pub(crate) rich_texts: Option<Raw>,
}

#[derive(Default)]
pub(crate) struct TextQuotePartial {
    text: Option<Box<str>>,
    position: Option<i32>,
    entities: Option<Box<[MessageEntity]>>,
    is_manual: Option<bool>,
    rich_texts: Option<Raw>,
}

pub(crate) static TEXT_QUOTE: Table = Table {
    fields: &[
        Field::new("text", Kind::Str, true, false),
        Field::new("position", Kind::I32, true, false),
        Field::new("entities", Kind::Array, false, false),
        Field::new("is_manual", Kind::Bool, false, false),
        Field::new("rich_texts", Kind::Opaque, false, false),
    ],
    keys: &[
        ("entities", 2),
        ("is_manual", 3),
        ("position", 1),
        ("rich_texts", 4),
        ("text", 0),
    ],
};

impl Decode for TextQuote {
    const TABLE: &'static Table = &TEXT_QUOTE;
    type Partial = TextQuotePartial;
    type Bits = [u64; 1];

    fn set(p: &mut TextQuotePartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.text = c.opt(Cursor::str)?,
            1 => p.position = c.opt(Cursor::i32)?,
            2 => p.entities = c.opt(|c| c.list(MessageEntity::decode))?,
            3 => p.is_manual = c.opt(Cursor::bool)?,
            _ => p.rich_texts = c.opt(Cursor::opaque)?,
        }
        Ok(())
    }

    fn finish(p: TextQuotePartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let text = required(p.text, "text", meta.span)?;
        let position = required(p.position, "position", meta.span)?;
        Ok(Self {
            meta,
            text,
            position,
            entities: p.entities,
            is_manual: p.is_manual,
            rich_texts: p.rich_texts,
        })
    }
}

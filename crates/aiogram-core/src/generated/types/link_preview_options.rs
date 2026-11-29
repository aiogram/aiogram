// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `LinkPreviewOptions`: Bot API 10.5, `.butcher/types/LinkPreviewOptions/entity.json` at
//! 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table};

#[derive(Debug)]
pub(crate) struct LinkPreviewOptions {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) is_disabled: Option<bool>,
    pub(crate) url: Option<Box<str>>,
    pub(crate) prefer_small_media: Option<bool>,
    pub(crate) prefer_large_media: Option<bool>,
    pub(crate) show_above_text: Option<bool>,
}

#[derive(Default)]
pub(crate) struct LinkPreviewOptionsPartial {
    is_disabled: Option<bool>,
    url: Option<Box<str>>,
    prefer_small_media: Option<bool>,
    prefer_large_media: Option<bool>,
    show_above_text: Option<bool>,
}

pub(crate) static LINK_PREVIEW_OPTIONS: Table = Table {
    fields: &[
        Field::new("is_disabled", Kind::Bool, false, false),
        Field::new("url", Kind::Str, false, false),
        Field::new("prefer_small_media", Kind::Bool, false, false),
        Field::new("prefer_large_media", Kind::Bool, false, false),
        Field::new("show_above_text", Kind::Bool, false, false),
    ],
    keys: &[
        ("is_disabled", 0),
        ("prefer_large_media", 3),
        ("prefer_small_media", 2),
        ("show_above_text", 4),
        ("url", 1),
    ],
};

impl Decode for LinkPreviewOptions {
    const TABLE: &'static Table = &LINK_PREVIEW_OPTIONS;
    type Partial = LinkPreviewOptionsPartial;
    type Bits = [u64; 1];

    fn set(p: &mut LinkPreviewOptionsPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.is_disabled = c.opt(Cursor::bool)?,
            1 => p.url = c.opt(Cursor::str)?,
            2 => p.prefer_small_media = c.opt(Cursor::bool)?,
            3 => p.prefer_large_media = c.opt(Cursor::bool)?,
            _ => p.show_above_text = c.opt(Cursor::bool)?,
        }
        Ok(())
    }

    fn finish(p: LinkPreviewOptionsPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        Ok(Self {
            meta,
            is_disabled: p.is_disabled,
            url: p.url,
            prefer_small_media: p.prefer_small_media,
            prefer_large_media: p.prefer_large_media,
            show_above_text: p.show_above_text,
        })
    }
}

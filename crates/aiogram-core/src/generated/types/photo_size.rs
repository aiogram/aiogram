// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `PhotoSize`: Bot API 10.5, `.butcher/types/PhotoSize/entity.json` at 2a678e8e.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, required};

#[derive(Debug)]
pub(crate) struct PhotoSize {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) file_id: Box<str>,
    pub(crate) file_unique_id: Box<str>,
    pub(crate) width: i32,
    pub(crate) height: i32,
    pub(crate) file_size: Option<i64>,
}

#[derive(Default)]
pub(crate) struct PhotoSizePartial {
    file_id: Option<Box<str>>,
    file_unique_id: Option<Box<str>>,
    width: Option<i32>,
    height: Option<i32>,
    file_size: Option<i64>,
}

pub(crate) static PHOTO_SIZE: Table = Table {
    fields: &[
        Field::new("file_id", Kind::Str, true, false),
        Field::new("file_unique_id", Kind::Str, true, false),
        Field::new("width", Kind::I32, true, false),
        Field::new("height", Kind::I32, true, false),
        Field::new("file_size", Kind::I64, false, false),
    ],
    keys: &[
        ("file_id", 0),
        ("file_size", 4),
        ("file_unique_id", 1),
        ("height", 3),
        ("width", 2),
    ],
};

impl Decode for PhotoSize {
    const TABLE: &'static Table = &PHOTO_SIZE;
    type Partial = PhotoSizePartial;
    type Bits = [u64; 1];

    fn set(p: &mut PhotoSizePartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.file_id = c.opt(Cursor::str)?,
            1 => p.file_unique_id = c.opt(Cursor::str)?,
            2 => p.width = c.opt(Cursor::i32)?,
            3 => p.height = c.opt(Cursor::i32)?,
            _ => p.file_size = c.opt(Cursor::i64)?,
        }
        Ok(())
    }

    fn finish(p: PhotoSizePartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let file_id = required(p.file_id, "file_id", meta.span)?;
        let file_unique_id = required(p.file_unique_id, "file_unique_id", meta.span)?;
        let width = required(p.width, "width", meta.span)?;
        let height = required(p.height, "height", meta.span)?;
        Ok(Self {
            meta,
            file_id,
            file_unique_id,
            width,
            height,
            file_size: p.file_size,
        })
    }
}

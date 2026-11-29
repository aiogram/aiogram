// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `InlineKeyboardButton`: Bot API 10.5, `.butcher/types/InlineKeyboardButton/entity.json` at
//! 2a678e8e.
//! Hot: `text`, `url`, `callback_data`; the other fields are in a boxed cold struct.

use crate::decode::{Cursor, Decode, DecodeResult, Field, Kind, Meta, Raw, Table, required};

#[derive(Debug)]
pub(crate) struct InlineKeyboardButton {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) text: Box<str>,
    pub(crate) url: Option<Box<str>>,
    pub(crate) callback_data: Option<Box<str>>,
    pub(crate) cold: Option<Box<InlineKeyboardButtonCold>>,
}

#[derive(Debug)]
pub(crate) struct InlineKeyboardButtonCold {
    pub(crate) icon_custom_emoji_id: Option<Box<str>>,
    pub(crate) style: Option<Box<str>>,
    pub(crate) web_app: Option<Raw>,
    pub(crate) login_url: Option<Raw>,
    pub(crate) switch_inline_query: Option<Box<str>>,
    pub(crate) switch_inline_query_current_chat: Option<Box<str>>,
    pub(crate) switch_inline_query_chosen_chat: Option<Raw>,
    pub(crate) copy_text: Option<Raw>,
    pub(crate) callback_game: Option<Raw>,
    pub(crate) pay: Option<bool>,
    pub(crate) disabled: Option<Raw>,
}

#[derive(Default)]
pub(crate) struct InlineKeyboardButtonPartial {
    text: Option<Box<str>>,
    icon_custom_emoji_id: Option<Box<str>>,
    style: Option<Box<str>>,
    url: Option<Box<str>>,
    callback_data: Option<Box<str>>,
    web_app: Option<Raw>,
    login_url: Option<Raw>,
    switch_inline_query: Option<Box<str>>,
    switch_inline_query_current_chat: Option<Box<str>>,
    switch_inline_query_chosen_chat: Option<Raw>,
    copy_text: Option<Raw>,
    callback_game: Option<Raw>,
    pay: Option<bool>,
    disabled: Option<Raw>,
}

pub(crate) static INLINE_KEYBOARD_BUTTON: Table = Table {
    fields: &[
        Field::new("text", Kind::Str, true, false),
        Field::new("icon_custom_emoji_id", Kind::Str, false, true),
        Field::new("style", Kind::Str, false, true),
        Field::new("url", Kind::Str, false, false),
        Field::new("callback_data", Kind::Str, false, false),
        Field::new("web_app", Kind::Opaque, false, true),
        Field::new("login_url", Kind::Opaque, false, true),
        Field::new("switch_inline_query", Kind::Str, false, true),
        Field::new("switch_inline_query_current_chat", Kind::Str, false, true),
        Field::new("switch_inline_query_chosen_chat", Kind::Opaque, false, true),
        Field::new("copy_text", Kind::Opaque, false, true),
        Field::new("callback_game", Kind::Opaque, false, true),
        Field::new("pay", Kind::Bool, false, true),
        Field::new("disabled", Kind::Opaque, false, true),
    ],
    keys: &[
        ("callback_data", 4),
        ("callback_game", 11),
        ("copy_text", 10),
        ("disabled", 13),
        ("icon_custom_emoji_id", 1),
        ("login_url", 6),
        ("pay", 12),
        ("style", 2),
        ("switch_inline_query", 7),
        ("switch_inline_query_chosen_chat", 9),
        ("switch_inline_query_current_chat", 8),
        ("text", 0),
        ("url", 3),
        ("web_app", 5),
    ],
};

impl Decode for InlineKeyboardButton {
    const TABLE: &'static Table = &INLINE_KEYBOARD_BUTTON;
    type Partial = InlineKeyboardButtonPartial;
    type Bits = [u64; 1];

    fn set(p: &mut InlineKeyboardButtonPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            0 => p.text = c.opt(Cursor::str)?,
            1 => p.icon_custom_emoji_id = c.opt(Cursor::str)?,
            2 => p.style = c.opt(Cursor::str)?,
            3 => p.url = c.opt(Cursor::str)?,
            4 => p.callback_data = c.opt(Cursor::str)?,
            5 => p.web_app = c.opt(Cursor::opaque)?,
            6 => p.login_url = c.opt(Cursor::opaque)?,
            7 => p.switch_inline_query = c.opt(Cursor::str)?,
            8 => p.switch_inline_query_current_chat = c.opt(Cursor::str)?,
            9 => p.switch_inline_query_chosen_chat = c.opt(Cursor::opaque)?,
            10 => p.copy_text = c.opt(Cursor::opaque)?,
            11 => p.callback_game = c.opt(Cursor::opaque)?,
            12 => p.pay = c.opt(Cursor::bool)?,
            _ => p.disabled = c.opt(Cursor::opaque)?,
        }
        Ok(())
    }

    fn finish(p: InlineKeyboardButtonPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let text = required(p.text, "text", meta.span)?;
        let cold = if p.icon_custom_emoji_id.is_some()
            || p.style.is_some()
            || p.web_app.is_some()
            || p.login_url.is_some()
            || p.switch_inline_query.is_some()
            || p.switch_inline_query_current_chat.is_some()
            || p.switch_inline_query_chosen_chat.is_some()
            || p.copy_text.is_some()
            || p.callback_game.is_some()
            || p.pay.is_some()
            || p.disabled.is_some()
        {
            Some(Box::new(InlineKeyboardButtonCold {
                icon_custom_emoji_id: p.icon_custom_emoji_id,
                style: p.style,
                web_app: p.web_app,
                login_url: p.login_url,
                switch_inline_query: p.switch_inline_query,
                switch_inline_query_current_chat: p.switch_inline_query_current_chat,
                switch_inline_query_chosen_chat: p.switch_inline_query_chosen_chat,
                copy_text: p.copy_text,
                callback_game: p.callback_game,
                pay: p.pay,
                disabled: p.disabled,
            }))
        } else {
            None
        };
        Ok(Self {
            meta,
            text,
            url: p.url,
            callback_data: p.callback_data,
            cold,
        })
    }
}

// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `Update`: Bot API 10.5, `.butcher/types/Update/entity.json` at 2a678e8e.
//! Hot: `update_id`; every other field is in the sorted cold vec.

use crate::decode::{
    ColdField, Cursor, Decode, DecodeResult, Field, Kind, Meta, Raw, Site, Table, cold_finish,
    cold_set, required,
};
use crate::generated::types::{CallbackQuery, Message};

/// Field ids of `Update` (table order).
pub(crate) mod field {
    pub(crate) const UPDATE_ID: u16 = 0;
    pub(crate) const MESSAGE: u16 = 1;
    pub(crate) const EDITED_MESSAGE: u16 = 2;
    pub(crate) const CHANNEL_POST: u16 = 3;
    pub(crate) const EDITED_CHANNEL_POST: u16 = 4;
    pub(crate) const BUSINESS_CONNECTION: u16 = 5;
    pub(crate) const BUSINESS_MESSAGE: u16 = 6;
    pub(crate) const EDITED_BUSINESS_MESSAGE: u16 = 7;
    pub(crate) const DELETED_BUSINESS_MESSAGES: u16 = 8;
    pub(crate) const GUEST_MESSAGE: u16 = 9;
    pub(crate) const MESSAGE_REACTION: u16 = 10;
    pub(crate) const MESSAGE_REACTION_COUNT: u16 = 11;
    pub(crate) const INLINE_QUERY: u16 = 12;
    pub(crate) const CHOSEN_INLINE_RESULT: u16 = 13;
    pub(crate) const CALLBACK_QUERY: u16 = 14;
    pub(crate) const SHIPPING_QUERY: u16 = 15;
    pub(crate) const PRE_CHECKOUT_QUERY: u16 = 16;
    pub(crate) const PURCHASED_PAID_MEDIA: u16 = 17;
    pub(crate) const POLL: u16 = 18;
    pub(crate) const POLL_ANSWER: u16 = 19;
    pub(crate) const MY_CHAT_MEMBER: u16 = 20;
    pub(crate) const CHAT_MEMBER: u16 = 21;
    pub(crate) const CHAT_JOIN_REQUEST: u16 = 22;
    pub(crate) const CHAT_BOOST: u16 = 23;
    pub(crate) const REMOVED_CHAT_BOOST: u16 = 24;
    pub(crate) const MANAGED_BOT: u16 = 25;
    pub(crate) const SUBSCRIPTION: u16 = 26;
    pub(crate) const STOPPED_MESSAGE_GENERATION: u16 = 27;
    pub(crate) const WIDGET_QUERY: u16 = 28;
    pub(crate) const SHARED_WIDGET_QUERY: u16 = 29;
}

#[derive(Debug)]
pub(crate) struct Update {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) update_id: i64,
    /// sorted by field id
    pub(crate) cold: Box<[UpdateCold]>,
}

#[derive(Debug)]
pub(crate) enum UpdateCold {
    Message(Box<Message>),
    EditedMessage(Box<Message>),
    ChannelPost(Box<Message>),
    CallbackQuery(Box<CallbackQuery>),
    /// a field outside the decoded set, by id
    Opaque(u16, Raw),
}

impl ColdField for UpdateCold {
    fn id(&self) -> u16 {
        match self {
            Self::Message(_) => field::MESSAGE,
            Self::EditedMessage(_) => field::EDITED_MESSAGE,
            Self::ChannelPost(_) => field::CHANNEL_POST,
            Self::CallbackQuery(_) => field::CALLBACK_QUERY,
            Self::Opaque(id, _) => *id,
        }
    }
}

#[derive(Default)]
pub(crate) struct UpdatePartial {
    update_id: Option<i64>,
    cold: Vec<UpdateCold>,
}

pub(crate) static UPDATE: Table = Table {
    fields: &[
        Field::new("update_id", Kind::I64, true, false),
        Field::new("message", Kind::Object, false, true),
        Field::new("edited_message", Kind::Object, false, true),
        Field::new("channel_post", Kind::Object, false, true),
        Field::new("edited_channel_post", Kind::Opaque, false, true),
        Field::new("business_connection", Kind::Opaque, false, true),
        Field::new("business_message", Kind::Opaque, false, true),
        Field::new("edited_business_message", Kind::Opaque, false, true),
        Field::new("deleted_business_messages", Kind::Opaque, false, true),
        Field::new("guest_message", Kind::Opaque, false, true),
        Field::new("message_reaction", Kind::Opaque, false, true),
        Field::new("message_reaction_count", Kind::Opaque, false, true),
        Field::new("inline_query", Kind::Opaque, false, true),
        Field::new("chosen_inline_result", Kind::Opaque, false, true),
        Field::new("callback_query", Kind::Object, false, true),
        Field::new("shipping_query", Kind::Opaque, false, true),
        Field::new("pre_checkout_query", Kind::Opaque, false, true),
        Field::new("purchased_paid_media", Kind::Opaque, false, true),
        Field::new("poll", Kind::Opaque, false, true),
        Field::new("poll_answer", Kind::Opaque, false, true),
        Field::new("my_chat_member", Kind::Opaque, false, true),
        Field::new("chat_member", Kind::Opaque, false, true),
        Field::new("chat_join_request", Kind::Opaque, false, true),
        Field::new("chat_boost", Kind::Opaque, false, true),
        Field::new("removed_chat_boost", Kind::Opaque, false, true),
        Field::new("managed_bot", Kind::Opaque, false, true),
        Field::new("subscription", Kind::Opaque, false, true),
        Field::new("stopped_message_generation", Kind::Opaque, false, true),
        Field::new("widget_query", Kind::Opaque, false, true),
        Field::new("shared_widget_query", Kind::Opaque, false, true),
    ],
    keys: &[
        ("business_connection", 5),
        ("business_message", 6),
        ("callback_query", 14),
        ("channel_post", 3),
        ("chat_boost", 23),
        ("chat_join_request", 22),
        ("chat_member", 21),
        ("chosen_inline_result", 13),
        ("deleted_business_messages", 8),
        ("edited_business_message", 7),
        ("edited_channel_post", 4),
        ("edited_message", 2),
        ("guest_message", 9),
        ("inline_query", 12),
        ("managed_bot", 25),
        ("message", 1),
        ("message_reaction", 10),
        ("message_reaction_count", 11),
        ("my_chat_member", 20),
        ("poll", 18),
        ("poll_answer", 19),
        ("pre_checkout_query", 16),
        ("purchased_paid_media", 17),
        ("removed_chat_boost", 24),
        ("shared_widget_query", 29),
        ("shipping_query", 15),
        ("stopped_message_generation", 27),
        ("subscription", 26),
        ("update_id", 0),
        ("widget_query", 28),
    ],
};

impl Decode for Update {
    const TABLE: &'static Table = &UPDATE;
    type Partial = UpdatePartial;
    type Bits = [u64; 1];
    const UNKNOWN_KEYS: Option<(&'static str, Site)> = Some(("Update", Site::UpdateType));

    fn set(p: &mut UpdatePartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        use UpdateCold as C;
        let cold = &mut p.cold;
        match id {
            field::UPDATE_ID => p.update_id = c.opt(Cursor::i64)?,
            field::MESSAGE => cold_set(
                cold,
                id,
                c.opt(|c| Message::decode(c).map(Box::new))?.map(C::Message),
            ),
            field::EDITED_MESSAGE => cold_set(
                cold,
                id,
                c.opt(|c| Message::decode(c).map(Box::new))?
                    .map(C::EditedMessage),
            ),
            field::CHANNEL_POST => cold_set(
                cold,
                id,
                c.opt(|c| Message::decode(c).map(Box::new))?
                    .map(C::ChannelPost),
            ),
            field::CALLBACK_QUERY => cold_set(
                cold,
                id,
                c.opt(|c| CallbackQuery::decode(c).map(Box::new))?
                    .map(C::CallbackQuery),
            ),
            _ => cold_set(
                cold,
                id,
                c.opt(Cursor::opaque)?.map(|raw| C::Opaque(id, raw)),
            ),
        }
        Ok(())
    }

    fn finish(p: UpdatePartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let update_id = required(p.update_id, "update_id", meta.span)?;
        Ok(Self {
            meta,
            update_id,
            cold: cold_finish(p.cold),
        })
    }
}

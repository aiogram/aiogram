// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageOrigin`: tagged by `type` (10 Layer 1, D107). An unknown tag or a malformed member is
//! `Unknown`, carrying the fields all four variants share (`type`, `date`) and the raw member.

use crate::decode::{
    Cursor, Decode, DecodeResult, Field, Kind, Meta, Table, Union, UnixTime, UnknownMember,
    required,
};
use crate::generated::types::{
    MessageOriginChannel, MessageOriginChat, MessageOriginHiddenUser, MessageOriginUser,
};

#[derive(Debug)]
pub(crate) enum MessageOrigin {
    User(MessageOriginUser),
    HiddenUser(MessageOriginHiddenUser),
    Chat(MessageOriginChat),
    Channel(MessageOriginChannel),
    /// `UnknownMessageOrigin`; the tag is `UnknownMember.tag`
    Unknown(Box<UnknownMember<MessageOriginCommon>>),
}

impl Union for MessageOrigin {
    const ENTITY: &'static str = "MessageOrigin";
    const KEY: &'static str = "type";
    type Common = MessageOriginCommon;

    fn variant(value: Option<&[u8]>, c: &mut Cursor<'_>) -> Option<DecodeResult<Self>> {
        Some(match value? {
            br#""user""# => MessageOriginUser::decode(c).map(Self::User),
            br#""hidden_user""# => MessageOriginHiddenUser::decode(c).map(Self::HiddenUser),
            br#""chat""# => MessageOriginChat::decode(c).map(Self::Chat),
            br#""channel""# => MessageOriginChannel::decode(c).map(Self::Channel),
            _ => return None,
        })
    }

    fn unknown(member: UnknownMember<MessageOriginCommon>) -> Self {
        Self::Unknown(Box::new(member))
    }
}

/// The fields every `MessageOrigin` variant has.
#[derive(Debug)]
pub(crate) struct MessageOriginCommon {
    pub(crate) meta: Meta<[u64; 1]>,
    pub(crate) date: UnixTime,
}

#[derive(Default)]
pub(crate) struct MessageOriginCommonPartial {
    date: Option<UnixTime>,
}

pub(crate) static MESSAGE_ORIGIN_COMMON: Table = Table {
    fields: &[
        Field::new("type", Kind::Tag, false, false),
        Field::new("date", Kind::UnixTime, true, false),
    ],
    keys: &[("date", 1), ("type", 0)],
};

impl Decode for MessageOriginCommon {
    const TABLE: &'static Table = &MESSAGE_ORIGIN_COMMON;
    type Partial = MessageOriginCommonPartial;
    type Bits = [u64; 1];

    fn set(p: &mut MessageOriginCommonPartial, id: u16, c: &mut Cursor<'_>) -> DecodeResult<()> {
        match id {
            // the tag, kept in `UnknownMember.tag`
            0 => drop(c.opaque()?),
            _ => p.date = c.opt(Cursor::time)?,
        }
        Ok(())
    }

    fn finish(p: MessageOriginCommonPartial, meta: Meta<[u64; 1]>) -> DecodeResult<Self> {
        let date = required(p.date, "date", meta.span)?;
        Ok(Self { meta, date })
    }
}

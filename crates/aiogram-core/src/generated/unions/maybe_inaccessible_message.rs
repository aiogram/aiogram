// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MaybeInaccessibleMessage`: undiscriminated, the predicate `date == 0` selects
//! `InaccessibleMessage` (D85, D107; no declaration-order fallback). A malformed member is
//! `Unknown`, carrying the fields both members share, which are exactly `InaccessibleMessage`'s.

use crate::decode::{Cursor, Decode, DecodeResult, Union, UnknownMember};
use crate::generated::types::{InaccessibleMessage, Message};

#[derive(Debug)]
pub(crate) enum MaybeInaccessibleMessage {
    Message(Box<Message>),
    Inaccessible(InaccessibleMessage),
    /// `UnknownMaybeInaccessibleMessage`
    Unknown(Box<UnknownMember<InaccessibleMessage>>),
}

impl Union for MaybeInaccessibleMessage {
    const ENTITY: &'static str = "MaybeInaccessibleMessage";
    const KEY: &'static str = "date";
    type Common = InaccessibleMessage;

    fn variant(value: Option<&[u8]>, c: &mut Cursor<'_>) -> Option<DecodeResult<Self>> {
        Some(if value == Some(b"0") {
            InaccessibleMessage::decode(c).map(Self::Inaccessible)
        } else {
            Message::decode(c).map(|message| Self::Message(Box::new(message)))
        })
    }

    fn unknown(member: UnknownMember<InaccessibleMessage>) -> Self {
        Self::Unknown(Box::new(member))
    }
}

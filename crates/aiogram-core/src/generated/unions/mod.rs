// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! Decoded unions of the spike types, with their `Unknown…` variants (C-19 emits them).

mod maybe_inaccessible_message;
mod message_origin;

pub(crate) use maybe_inaccessible_message::MaybeInaccessibleMessage;
pub(crate) use message_origin::{MESSAGE_ORIGIN_COMMON, MessageOrigin, MessageOriginCommon};

// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! Wire enums of the spike types (C-19 emits them).

mod chat_type;
mod message_entity_type;

pub(crate) use chat_type::ChatType;
pub(crate) use message_entity_type::MessageEntityType;

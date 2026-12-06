// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! The B spike's Bot API methods in the emitted shape (PD-30, C-20's golden): a parameter table
//! and one `method!` call per method, no per-method logic (`crate::methods` holds it).

mod send_message;

pub(crate) use send_message::SendMessage;

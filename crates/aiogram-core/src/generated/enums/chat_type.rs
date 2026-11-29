// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `ChatType`: the values of `aiogram.enums.ChatType` (3.x `.butcher/enums/ChatType.yml`, `Chat.type` + static `sender`), sorted.

use crate::decode::WireEnum;

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum ChatType {
    Channel,
    Group,
    Private,
    Sender,
    Supergroup,
    /// a value this version does not know (10 Layer 1)
    Unknown(Box<str>),
}

impl WireEnum for ChatType {
    const NAME: &'static str = "ChatType";
    const NAMES: &'static [&'static str] = &["channel", "group", "private", "sender", "supergroup"];
    const KNOWN: &'static [Self] = &[
        Self::Channel,
        Self::Group,
        Self::Private,
        Self::Sender,
        Self::Supergroup,
    ];

    fn unknown(value: Box<str>) -> Self {
        Self::Unknown(value)
    }
}

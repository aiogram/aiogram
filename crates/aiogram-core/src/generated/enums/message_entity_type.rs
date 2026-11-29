// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff
//! `MessageEntityType`: the values of `aiogram.enums.MessageEntityType` (3.x `.butcher/enums/MessageEntityType.yml`, `MessageEntity.type`), sorted.

use crate::decode::WireEnum;

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum MessageEntityType {
    BankCardNumber,
    Blockquote,
    Bold,
    BotCommand,
    Cashtag,
    Code,
    CustomEmoji,
    DateTime,
    Email,
    ExpandableBlockquote,
    Hashtag,
    Italic,
    Mention,
    PhoneNumber,
    Pre,
    Spoiler,
    Strikethrough,
    TextLink,
    TextMention,
    TonAddress,
    Underline,
    Url,
    /// a value this version does not know (10 Layer 1)
    Unknown(Box<str>),
}

impl WireEnum for MessageEntityType {
    const NAME: &'static str = "MessageEntityType";
    const NAMES: &'static [&'static str] = &[
        "bank_card_number",
        "blockquote",
        "bold",
        "bot_command",
        "cashtag",
        "code",
        "custom_emoji",
        "date_time",
        "email",
        "expandable_blockquote",
        "hashtag",
        "italic",
        "mention",
        "phone_number",
        "pre",
        "spoiler",
        "strikethrough",
        "text_link",
        "text_mention",
        "ton_address",
        "underline",
        "url",
    ];
    const KNOWN: &'static [Self] = &[
        Self::BankCardNumber,
        Self::Blockquote,
        Self::Bold,
        Self::BotCommand,
        Self::Cashtag,
        Self::Code,
        Self::CustomEmoji,
        Self::DateTime,
        Self::Email,
        Self::ExpandableBlockquote,
        Self::Hashtag,
        Self::Italic,
        Self::Mention,
        Self::PhoneNumber,
        Self::Pre,
        Self::Spoiler,
        Self::Strikethrough,
        Self::TextLink,
        Self::TextMention,
        Self::TonAddress,
        Self::Underline,
        Self::Url,
    ];

    fn unknown(value: Box<str>) -> Self {
        Self::Unknown(value)
    }
}

//! B-04 acceptance: the spike types of `crate::generated` on the A-04 corpus and the forward-compat
//! cases (10 Layer 1).

use std::sync::Arc;

use super::corpus::{corpus, json_keys};
use crate::decode::{
    ColdField, Decode, Decoded, ErrorKind, Event, Field, Item, Kind, Meta, Options, Response, Site,
    Table, UnknownMember, bit, cold_get, decode_response, decode_update, decode_updates, event,
};
use crate::generated::TABLES;
use crate::generated::enums::{ChatType, MessageEntityType};
use crate::generated::types::{
    CallbackQuery, Chat, InaccessibleMessage, InlineKeyboardButton, InlineKeyboardMarkup,
    LinkPreviewOptions, Message, MessageCold, MessageEntity, MessageEntityCold,
    MessageOriginChannel, MessageOriginChat, MessageOriginHiddenUser, MessageOriginUser, PhotoSize,
    ReplyParameters, TextQuote, UPDATE, Update, UpdateCold, User, message_field, update_field,
};
use crate::generated::unions::{MaybeInaccessibleMessage, MessageOrigin, MessageOriginCommon};

const STRICT: Options = Options { strict: true };

// ---- the debug walk: every decoded object accounts for exactly its JSON keys ----

struct Walker<'b> {
    buf: &'b [u8],
    objects: usize,
}

impl Walker<'_> {
    fn node<B: AsRef<[u64]>>(&mut self, name: &str, table: &Table, meta: &Meta<B>) {
        self.objects += 1;
        assert!(meta.unknown.is_empty(), "{name}: unknown keys");
        let mut keys = json_keys(self.buf, meta.span);
        keys.sort();
        keys.dedup();
        let mut set = Vec::new();
        for (id, field) in table.fields.iter().enumerate() {
            if bit(meta.present.as_ref(), u16::try_from(id).unwrap()) {
                assert_ne!(field.kind, Kind::Opaque, "{name}.{}: opaque", field.wire);
                set.push(field.wire.to_owned());
            }
        }
        set.sort();
        assert_eq!(set, keys, "{name}");
    }
}

trait Walk {
    fn walk(&self, w: &mut Walker<'_>);
}

impl<T: Walk + ?Sized> Walk for Box<T> {
    fn walk(&self, w: &mut Walker<'_>) {
        (**self).walk(w);
    }
}

impl<T: Walk> Walk for Option<T> {
    fn walk(&self, w: &mut Walker<'_>) {
        if let Some(value) = self {
            value.walk(w);
        }
    }
}

impl<T: Walk> Walk for [T] {
    fn walk(&self, w: &mut Walker<'_>) {
        for value in self {
            value.walk(w);
        }
    }
}

macro_rules! walk {
    ($ty:ident $(, $child:ident)*) => {
        impl Walk for $ty {
            fn walk(&self, w: &mut Walker<'_>) {
                w.node(stringify!($ty), <$ty as Decode>::TABLE, &self.meta);
                $(self.$child.walk(w);)*
            }
        }
    };
}

walk!(User);
walk!(Chat);
walk!(PhotoSize);
walk!(LinkPreviewOptions);
walk!(InlineKeyboardButton);
walk!(InlineKeyboardMarkup, inline_keyboard);
walk!(MessageEntity, cold);
walk!(TextQuote, entities);
walk!(ReplyParameters, quote_entities);
walk!(InaccessibleMessage, chat);
walk!(CallbackQuery, from_user, message);
walk!(MessageOriginUser, sender_user);
walk!(MessageOriginHiddenUser);
walk!(MessageOriginChat, sender_chat);
walk!(MessageOriginChannel, chat);
walk!(
    Message,
    chat,
    from_user,
    reply_to_message,
    entities,
    photo,
    caption_entities,
    reply_markup,
    cold
);
walk!(Update, cold);

impl Walk for MessageEntityCold {
    fn walk(&self, w: &mut Walker<'_>) {
        self.user.walk(w);
    }
}

impl Walk for MessageCold {
    fn walk(&self, w: &mut Walker<'_>) {
        match self {
            Self::SenderChat(v) | Self::GuestBotCallerChat(v) => v.walk(w),
            Self::SenderBusinessBot(v)
            | Self::ViaBot(v)
            | Self::GuestBotCallerUser(v)
            | Self::LeftChatMember(v)
            | Self::ReceiverUser(v) => v.walk(w),
            Self::ForwardOrigin(v) => v.walk(w),
            Self::Quote(v) => v.walk(w),
            Self::LinkPreviewOptions(v) => v.walk(w),
            Self::NewChatMembers(v) => v.walk(w),
            Self::NewChatPhoto(v) => v.walk(w),
            Self::PinnedMessage(v) => v.walk(w),
            Self::Opaque(id, _) => panic!("opaque Message field {id}"),
            // scalars
            _ => {}
        }
    }
}

impl Walk for UpdateCold {
    fn walk(&self, w: &mut Walker<'_>) {
        match self {
            Self::Message(v) | Self::EditedMessage(v) | Self::ChannelPost(v) => v.walk(w),
            Self::CallbackQuery(v) => v.walk(w),
            Self::Opaque(id, _) => panic!("opaque update field {}", UPDATE.wire(*id)),
        }
    }
}

impl Walk for MessageOrigin {
    fn walk(&self, w: &mut Walker<'_>) {
        match self {
            Self::User(v) => v.walk(w),
            Self::HiddenUser(v) => v.walk(w),
            Self::Chat(v) => v.walk(w),
            Self::Channel(v) => v.walk(w),
            Self::Unknown(_) => panic!("UnknownMessageOrigin"),
        }
    }
}

impl Walk for MaybeInaccessibleMessage {
    fn walk(&self, w: &mut Walker<'_>) {
        match self {
            Self::Message(v) => v.walk(w),
            Self::Inaccessible(v) => v.walk(w),
            Self::Unknown(_) => panic!("UnknownMaybeInaccessibleMessage"),
        }
    }
}

/// Walks a decoded tree over its buffer; the number of objects it checked.
fn walked<T: Walk + ?Sized>(buf: &[u8], value: &T) -> usize {
    let mut w = Walker { buf, objects: 0 };
    value.walk(&mut w);
    w.objects
}

// ---- helpers ----

fn decoded(json: &[u8], options: Options) -> Decoded<Item<Update>> {
    decode_update::<Update>(Arc::from(json), options)
}

fn update(json: &[u8]) -> Update {
    let out = decoded(json, Options::default());
    out.value.data.unwrap()
}

fn event_type(u: &Update, buf: &[u8]) -> Option<String> {
    Some(match event(&UPDATE, &u.cold, &u.meta, buf)? {
        Event::Known(name, _) => name.to_owned(),
        Event::Unknown(key) => String::from_utf8(key.key.slice(buf)?.to_vec()).ok()?,
    })
}

fn message(u: &Update) -> &Message {
    match cold_get(&u.cold, update_field::MESSAGE) {
        Some(UpdateCold::Message(m)) => m,
        other => panic!("no message: {other:?}"),
    }
}

fn cold(m: &Message, id: u16) -> &MessageCold {
    cold_get(&m.cold, id).unwrap_or_else(|| panic!("cold field {id} not set"))
}

fn origin(m: &Message) -> &MessageOrigin {
    match cold(m, message_field::FORWARD_ORIGIN) {
        MessageCold::ForwardOrigin(o) => o,
        other => panic!("{other:?}"),
    }
}

fn pinned(m: &Message) -> &MaybeInaccessibleMessage {
    match cold(m, message_field::PINNED_MESSAGE) {
        MessageCold::PinnedMessage(p) => p,
        other => panic!("{other:?}"),
    }
}

fn replace(id: &str, from: &str, to: &str) -> Vec<u8> {
    let json = String::from_utf8(corpus(id)).unwrap();
    assert!(json.contains(from), "{id}: {from}");
    json.replacen(from, to, 1).into_bytes()
}

// ---- gated fixtures ----

const GATED_UPDATES: [&str; 4] = [
    "update.realistic",
    "update.text.small",
    "update.callback",
    "update.media.large",
];
const UPDATE_FIELDS: [&str; 4] = [
    "message",
    "edited_message",
    "channel_post",
    "callback_query",
];

#[test]
fn gated_updates_decode_strict_with_every_key_accounted() {
    for id in GATED_UPDATES {
        let buf = corpus(id);
        let out = decoded(&buf, STRICT);
        assert!(out.first_seen.is_empty(), "{id}");
        let u = out.value.data.unwrap_or_else(|e| panic!("{id}: {e:?}"));
        assert!(walked(&buf, &u) > 2, "{id}");
        let kind = event_type(&u, &buf).unwrap();
        assert!(UPDATE_FIELDS.contains(&kind.as_str()), "{id}: {kind}");
    }
}

#[test]
fn gated_batch_decodes_strict_with_every_key_accounted() {
    let body = corpus("response.getUpdates.100.spike");
    let out = decode_updates::<Update>(&body, STRICT).unwrap();
    assert!(out.first_seen.is_empty());
    let Response::Ok(items) = out.value else {
        panic!("not ok")
    };
    assert_eq!(items.len(), 100);
    let mut kinds = Vec::new();
    for (index, item) in items.iter().enumerate() {
        let u = item
            .data
            .as_ref()
            .unwrap_or_else(|e| panic!("{index}: {e:?}"));
        walked(&item.raw, u);
        kinds.push(event_type(u, &item.raw).unwrap());
    }
    // the B-00 pattern: 40 text.small, 35 realistic, 20 callback, 5 media.large as channel_post
    let count = |k: &str| kinds.iter().filter(|x| *x == k).count();
    assert_eq!(
        (
            count("message"),
            count("callback_query"),
            count("channel_post")
        ),
        (75, 20, 5)
    );
}

#[test]
fn gated_send_message_response_decodes_strict() {
    let body = corpus("response.sendMessage");
    let out = decode_response(&body, Message::decode, STRICT).unwrap();
    assert!(out.first_seen.is_empty());
    let Response::Ok(m) = out.value else {
        panic!("not ok")
    };
    walked(&body, &m);
}

#[test]
fn gate_access_paths_are_hot() {
    // gate.toml access paths read inline fields, not the cold vec
    let u = update(&corpus("update.realistic"));
    let m = message(&u);
    assert!(m.caption.is_some());
    assert_eq!(
        m.caption_entities.as_deref().unwrap()[0].r#type,
        MessageEntityType::Bold
    );
    assert!(m.from_user.as_ref().unwrap().id > 0 && m.chat.id != 0);
    let small = update(&corpus("update.text.small"));
    assert!(message(&small).text.is_some());
}

// ---- forward compatibility (10 Layer 1) ----

#[test]
fn malformed_origin_is_unknown_with_error() {
    let buf = corpus("update.malformed-member");
    let u = update(&buf);
    let MessageOrigin::Unknown(member) = origin(message(&u)) else {
        panic!("not Unknown")
    };
    let UnknownMember {
        tag,
        common,
        raw,
        error,
    } = &**member;
    assert_eq!(tag.as_deref(), Some("user"));
    assert_eq!(common.as_ref().unwrap().date.0, 1_763_424_000);
    assert!(matches!(error.as_ref().unwrap().kind(), ErrorKind::Missing));
    assert_eq!(
        raw.slice(&buf).unwrap(),
        br#"{"type":"user","date":1763424000}"#
    );
    // strict: the Unknown is an error, the update fails as a whole
    assert!(decoded(&buf, STRICT).value.data.is_err());
}

#[test]
fn unknown_origin_tag_is_unknown_without_error() {
    let buf = replace(
        "update.malformed-member",
        r#""type":"user""#,
        r#""type":"future_origin""#,
    );
    let out = decoded(&buf, Options::default());
    let u = out.value.data.unwrap();
    let MessageOrigin::Unknown(member) = origin(message(&u)) else {
        panic!("not Unknown")
    };
    assert_eq!(member.tag.as_deref(), Some("future_origin"));
    assert!(member.error.is_none());
    let common: &MessageOriginCommon = member.common.as_ref().unwrap();
    assert_eq!(common.date.0, 1_763_424_000);
    assert!(decoded(&buf, STRICT).value.data.is_err());
}

#[test]
fn known_origin_variants_decode() {
    let user = r#"{"id":1,"is_bot":false,"first_name":"A"}"#;
    let chat = r#"{"id":-1,"type":"channel","title":"C"}"#;
    let cases = [
        format!(r#"{{"type":"user","date":5,"sender_user":{user}}}"#),
        r#"{"type":"hidden_user","date":5,"sender_user_name":"H"}"#.to_owned(),
        format!(r#"{{"type":"chat","date":5,"sender_chat":{chat},"author_signature":"S"}}"#),
        format!(r#"{{"type":"channel","date":5,"chat":{chat},"message_id":7}}"#),
    ];
    for (index, case) in cases.iter().enumerate() {
        let buf = replace(
            "update.malformed-member",
            r#"{"type":"user","date":1763424000}"#,
            case,
        );
        let u = decoded(&buf, STRICT).value.data.unwrap();
        let o = origin(message(&u));
        let variant = match o {
            MessageOrigin::User(_) => 0,
            MessageOrigin::HiddenUser(_) => 1,
            MessageOrigin::Chat(_) => 2,
            MessageOrigin::Channel(_) => 3,
            MessageOrigin::Unknown(_) => 4,
        };
        assert_eq!(variant, index);
        walked(&buf, &u);
    }
}

#[test]
fn origin_tag_is_a_constant() {
    // 3.x gives each variant's `type` a default: a direct decode needs no tag
    let o =
        MessageOriginHiddenUser::from_slice(br#"{"date":5,"sender_user_name":"H"}"#, 0).unwrap();
    assert_eq!(o.sender_user_name.as_ref(), "H");
    let mut tags = 0;
    for (name, table) in TABLES {
        for field in table.fields {
            if field.kind == Kind::Tag {
                assert!(
                    name.starts_with("MessageOrigin") && field.wire == "type" && !field.required
                );
                tags += 1;
            }
        }
    }
    // the four variants and the shared fields of Unknown
    assert_eq!(tags, 5);
}

#[test]
fn origin_tag_duplicates_and_escapes() {
    // last wins for the tag, as in decoding
    let buf = replace(
        "update.malformed-member",
        r#"{"type":"user","date":1763424000}"#,
        r#"{"type":"user","date":1,"type":"hidden_user","sender_user_name":"H"}"#,
    );
    let u = update(&buf);
    assert!(matches!(origin(message(&u)), MessageOrigin::HiddenUser(_)));
    // an escaped tag is compared as sent: an unknown tag (Telegram never escapes ASCII)
    let escaped = format!(r#""type":"{}u0075ser""#, '\\');
    let buf = replace("update.malformed-member", r#""type":"user""#, &escaped);
    let u = update(&buf);
    let MessageOrigin::Unknown(member) = origin(message(&u)) else {
        panic!("not Unknown")
    };
    assert_eq!(member.tag.as_deref(), Some("user"));
}

const PINNED_INACCESSIBLE: &str =
    r#""pinned_message":{"chat":{"id":1,"type":"private"},"message_id":9,"date":0}"#;

#[test]
fn date_zero_is_inaccessible() {
    let buf = replace(
        "update.malformed-member",
        r#""text":"forwarded","forward_origin":{"type":"user","date":1763424000}"#,
        PINNED_INACCESSIBLE,
    );
    let out = decoded(&buf, STRICT);
    let u = out.value.data.unwrap();
    let MaybeInaccessibleMessage::Inaccessible(inaccessible) = pinned(message(&u)) else {
        panic!("not Inaccessible")
    };
    assert_eq!((inaccessible.message_id, inaccessible.date), (9, 0));
    walked(&buf, &u);

    // the callback's message, date 0: the same union on CallbackQuery
    let buf = replace("update.callback", r#""date":1763424360"#, r#""date":0"#);
    let u = update(&buf);
    let Some(UpdateCold::CallbackQuery(q)) = u.cold.first() else {
        panic!()
    };
    assert!(matches!(
        q.message,
        Some(MaybeInaccessibleMessage::Inaccessible(_))
    ));
    // an Inaccessible member keeps the Message keys it does not know as unknown keys
    let Some(MaybeInaccessibleMessage::Inaccessible(m)) = &q.message else {
        panic!()
    };
    assert!(!m.meta.unknown.is_empty());
}

#[test]
fn date_duplicates_last_wins() {
    let chat = r#"{"id":1,"type":"private"}"#;
    let pin = |inner: &str| {
        replace(
            "update.malformed-member",
            r#""text":"forwarded","forward_origin":{"type":"user","date":1763424000}"#,
            &format!(r#""pinned_message":{inner}"#),
        )
    };
    let buf = pin(&format!(
        r#"{{"chat":{chat},"message_id":9,"date":5,"date":0}}"#
    ));
    let u = update(&buf);
    assert!(matches!(
        pinned(message(&u)),
        MaybeInaccessibleMessage::Inaccessible(i) if i.date == 0
    ));
    let buf = pin(&format!(
        r#"{{"chat":{chat},"message_id":9,"date":0,"date":5}}"#
    ));
    let u = update(&buf);
    assert!(matches!(
        pinned(message(&u)),
        MaybeInaccessibleMessage::Message(m) if m.date.0 == 5
    ));
}

#[test]
fn null_required_field() {
    // inside the union: absorbed as Unknown with the error (D107)
    let buf = replace(
        "update.malformed-member",
        r#""text":"forwarded","forward_origin":{"type":"user","date":1763424000}"#,
        r#""pinned_message":{"chat":null,"message_id":9,"date":5}"#,
    );
    let u = update(&buf);
    let MaybeInaccessibleMessage::Unknown(member) = pinned(message(&u)) else {
        panic!("not Unknown")
    };
    assert!(matches!(
        member.error.as_ref().unwrap().kind(),
        ErrorKind::Missing
    ));
    assert!(member.common.is_none());
    // outside any union: the update fails (10 Layer 2), its id still read
    let buf = replace("update.text.small", r#""chat":{"#, r#""chat":null,"x":{"#);
    let out = decoded(&buf, Options::default());
    let error = out.value.data.unwrap_err();
    assert!(matches!(error.error.kind(), ErrorKind::Missing));
    assert!(error.update_id.is_some());
}

#[test]
fn unknown_chat_type_is_unknown_variant() {
    let buf = replace(
        "update.text.small",
        r#""type":"private""#,
        r#""type":"future_chat""#,
    );
    let out = decoded(&buf, Options::default());
    let u = out.value.data.unwrap();
    assert_eq!(
        message(&u).chat.r#type,
        ChatType::Unknown("future_chat".into())
    );
    assert!(
        out.first_seen
            .iter()
            .all(|s| s.entity == "ChatType" && s.site == Site::Enum)
    );
    let strict = decoded(&buf, STRICT).value.data.unwrap_err();
    assert!(matches!(strict.error.kind(), ErrorKind::Strict(_)));
}

#[test]
fn unknown_update_type_is_its_key() {
    let buf = corpus("update.unknown-type");
    let u = update(&buf);
    assert!(u.cold.is_empty());
    assert_eq!(event_type(&u, &buf).as_deref(), Some("future_update"));
    let Some(Event::Unknown(unknown)) = event(&UPDATE, &u.cold, &u.meta, &buf) else {
        panic!()
    };
    assert!(
        unknown
            .value
            .slice(&buf)
            .unwrap()
            .starts_with(br#"{"id":"fu-1""#)
    );
    assert!(decoded(&buf, STRICT).value.data.is_err());
}

#[test]
fn event_follows_table_order_and_skips_null() {
    let small = String::from_utf8(corpus("update.text.small")).unwrap();
    let msg = &small[small.find(r#""message":"#).unwrap() + 10..small.trim_end().len() - 1];
    // edited_message before message in the input: message still wins (table order, as 3.x)
    let both = format!(r#"{{"update_id":1,"edited_message":{msg},"message":{msg}}}"#);
    assert_eq!(
        event_type(&update(both.as_bytes()), both.as_bytes()).as_deref(),
        Some("message")
    );
    let u = update(both.as_bytes());
    assert!(matches!(
        event(&UPDATE, &u.cold, &u.meta, both.as_bytes()),
        Some(Event::Known("message", UpdateCold::Message(_)))
    ));
    // a null event field is not the event
    let null = format!(r#"{{"update_id":1,"message":null,"channel_post":{msg}}}"#);
    assert_eq!(
        event_type(&update(null.as_bytes()), null.as_bytes()).as_deref(),
        Some("channel_post")
    );
    // an opaque update type is known by name
    let opaque = r#"{"update_id":1,"inline_query":{"id":"q"}}"#;
    let u = update(opaque.as_bytes());
    assert!(
        matches!(u.cold.first(), Some(UpdateCold::Opaque(id, _)) if *id == update_field::INLINE_QUERY)
    );
    assert_eq!(
        event_type(&u, opaque.as_bytes()).as_deref(),
        Some("inline_query")
    );
    // a null unknown key is not an event either
    let null_unknown = r#"{"update_id":1,"future_update":null}"#;
    assert!(event_type(&update(null_unknown.as_bytes()), null_unknown.as_bytes()).is_none());
    // nothing at all
    let none = r#"{"update_id":1}"#;
    assert!(event_type(&update(none.as_bytes()), none.as_bytes()).is_none());
}

#[test]
fn unknown_field_is_raw() {
    let buf = corpus("update.unknown-field");
    let u = update(&buf);
    let m = message(&u);
    assert_eq!(m.meta.unknown.len(), 1);
    assert_eq!(
        m.meta.unknown[0].key.slice(&buf).unwrap(),
        b"future_message_field"
    );
    assert_eq!(m.from_user.as_ref().unwrap().meta.unknown.len(), 1);
}

#[test]
fn chat_id_is_int_or_string() {
    use crate::decode::ChatId;
    let p = ReplyParameters::from_slice(br#"{"message_id":1,"chat_id":-100}"#, 0).unwrap();
    assert_eq!(p.chat_id, Some(ChatId::Id(-100)));
    let p = ReplyParameters::from_slice(br#"{"chat_id":"@chan"}"#, 0).unwrap();
    assert_eq!(p.chat_id, Some(ChatId::Username("@chan".into())));
    assert!(ReplyParameters::from_slice(br#"{"chat_id":true}"#, 0).is_err());
    assert!(ReplyParameters::from_slice(br#"{"chat_id":1.5}"#, 0).is_err());
}

#[test]
fn opaque_fields_are_raw_ranges() {
    // out-of-set fields decode as raw ranges in the cold vec
    let buf = corpus("update.unknown-enum");
    let u = update(&buf);
    let m = message(&u);
    let Some(MessageCold::Opaque(id, raw)) = cold_get(&m.cold, message_field::REFUNDED_PAYMENT)
    else {
        panic!()
    };
    assert_eq!(*id, message_field::REFUNDED_PAYMENT);
    assert!(
        raw.slice(&buf)
            .unwrap()
            .starts_with(br#"{"currency":"USD""#)
    );
}

// ---- tables ----

/// D109 / D92: exact reserved names, never a field's wire name or alias.
const RESERVED: &[&str] = &[
    "as_",
    "bot",
    "from_dict",
    "from_json",
    "model_copy",
    "model_dump",
    "model_dump_json",
    "model_extra",
    "model_fields",
    "model_validate",
    "model_validate_json",
    "raw",
    "raw_json",
    "replace",
    "to_dict",
    "to_json",
];

#[test]
fn no_table_maps_a_reserved_name() {
    for (name, table) in TABLES {
        for (key, _) in table.keys {
            assert!(!RESERVED.contains(key), "{name}.{key} is reserved");
        }
    }
}

#[test]
fn tables_are_consistent() {
    for (name, table) in TABLES {
        assert!(
            table
                .keys
                .windows(2)
                .all(|w| w[0].0.as_bytes() < w[1].0.as_bytes()),
            "{name}: keys not sorted or duplicated"
        );
        for (key, id) in table.keys {
            assert!(usize::from(*id) < table.fields.len(), "{name}.{key}");
        }
        for (id, field) in table.fields.iter().enumerate() {
            let id = u16::try_from(id).unwrap();
            assert_eq!(
                table.lookup(field.wire.as_bytes()),
                Some(id),
                "{name}.{}",
                field.wire
            );
            assert!(
                !(field.required && field.cold),
                "{name}.{}: required and cold",
                field.wire
            );
        }
        // every key is a wire name or the Python alias of one
        assert_eq!(
            table.keys.len(),
            table.fields.len() + table.keys.iter().filter(|(k, _)| *k == "from_user").count(),
            "{name}"
        );
    }
}

#[test]
fn field_new_keeps_its_arguments() {
    // the tables call it in const context only: this is its one runtime call
    let field = std::hint::black_box(Field::new)("date", Kind::UnixTime, true, false);
    assert_eq!(
        field,
        Field {
            wire: "date",
            kind: Kind::UnixTime,
            required: true,
            cold: false,
        }
    );
}

fn bits<T: Decode>() -> (usize, usize) {
    (
        T::Bits::default().as_ref().len(),
        T::TABLE.fields.len().div_ceil(64),
    )
}

#[test]
fn present_bitsets_fit_exactly() {
    for (width, need) in [
        bits::<Update>(),
        bits::<Message>(),
        bits::<User>(),
        bits::<Chat>(),
        bits::<MessageEntity>(),
        bits::<PhotoSize>(),
        bits::<TextQuote>(),
        bits::<InlineKeyboardMarkup>(),
        bits::<InlineKeyboardButton>(),
        bits::<CallbackQuery>(),
        bits::<InaccessibleMessage>(),
        bits::<MessageOriginUser>(),
        bits::<MessageOriginHiddenUser>(),
        bits::<MessageOriginChat>(),
        bits::<MessageOriginChannel>(),
        bits::<LinkPreviewOptions>(),
        bits::<ReplyParameters>(),
        bits::<MessageOriginCommon>(),
    ] {
        assert_eq!(width, need);
    }
    // the registry lists every type once
    assert_eq!(TABLES.len(), 18);
}

#[test]
fn cold_ids_are_sorted() {
    let buf = corpus("update.message.wide-sparse");
    let u = update(&buf);
    let ids: Vec<u16> = message(&u).cold.iter().map(ColdField::id).collect();
    assert!(!ids.is_empty() && ids.windows(2).all(|w| w[0] < w[1]));
}

// ---- emitted shape: data and trait impls only ----

/// Trait methods a generated file may define; anything else belongs in `*_ext.rs` (B-10).
const TRAIT_FNS: &[&str] = &["set", "finish", "variant", "unknown", "id"];
const HEADER: &str = "// HAND-WRITTEN SPIKE (PD-30): C-18/C-19 must reproduce this file byte-for-byte or record the diff";

fn rust_files(dir: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
    for entry in std::fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            rust_files(&path, out);
        } else if path.extension().is_some_and(|e| e == "rs") {
            out.push(path);
        }
    }
}

#[test]
fn generated_files_hold_only_data_and_trait_impls() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("src/generated");
    let mut files = Vec::new();
    rust_files(&root, &mut files);
    assert_eq!(files.len(), 25);
    let mut statics = 0;
    for path in files {
        let text = std::fs::read_to_string(&path).unwrap();
        statics += text.matches(": Table = Table {").count();
        assert_eq!(text.lines().next(), Some(HEADER), "{}", path.display());
        let mut impl_of = None;
        for raw in text.lines() {
            if raw == "}" {
                impl_of = None;
            }
            let line = raw.trim_start();
            if line.starts_with("impl") {
                // a trait impl (`impl Trait for Type {`), never an inherent one
                let header = line
                    .strip_prefix("impl ")
                    .and_then(|h| h.strip_suffix(" {"));
                let trait_impl =
                    header
                        .and_then(|h| h.split_once(" for "))
                        .is_some_and(|(t, ty)| {
                            !t.is_empty() && !ty.is_empty() && !t.contains(' ') && !ty.contains(' ')
                        });
                assert!(trait_impl, "{}: {line}", path.display());
                impl_of = Some(line.to_owned());
            }
            if let Some(rest) = line.split_once("fn ").map(|(_, r)| r)
                && !line.starts_with("//")
            {
                let name = rest.split(['(', '<']).next().unwrap();
                assert!(
                    TRAIT_FNS.contains(&name) && impl_of.is_some(),
                    "{}: fn {name}",
                    path.display()
                );
            }
        }
    }
    // every table is in the registry the reserved-name and table checks read
    assert_eq!(statics, TABLES.len());
}

// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used, clippy::panic)]

//! `resolve.rs` (C-09) on a small merged IR built here, and, behind `BUTCHER_LIVE=1`, the counts of the cached
//! 10.4 pair. Every test name holds `resolve`, so `cargo test -p butcher resolve` runs them all.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use butcher::Error;
use butcher::dsl::Helpers;
use butcher::fetch::{DEFAULT_CACHE, Fetched};
use butcher::ir::{Direction, Discriminator, Fact, Ir, Prim, TypeRef};
use butcher::merge::{self, Class, Pins, Side};
use butcher::overlay::Overlay;
use butcher::overlay::schema::{Rule, UnionRule};
use butcher::resolve::{
    BASE_RESERVED, Decode, Emit, EmitField, EmitType, UPDATE_RESERVED, resolve,
};
use butcher::sources::{html, openapi};
use serde_json::{Value, json};

fn prim(p: &str) -> Value {
    json!({ "prim": p })
}

fn r(name: &str) -> Value {
    json!({ "ref": name })
}

/// A field; `req` / `resp`: `None` = no usage on that side, `Some(required)`.
fn f(name: &str, ty: Value, req: Option<bool>, resp: Option<bool>) -> Value {
    let mut v = json!({ "name": name, "type": { "value": ty } });
    if let Some(x) = req {
        v["request"] = json!({ "required": { "value": x } });
    }
    if let Some(x) = resp {
        v["response"] = json!({ "required": { "value": x } });
    }
    v
}

/// A required param.
fn p(name: &str, ty: Value) -> Value {
    json!({ "name": name, "type": { "value": ty }, "required": { "value": true } })
}

/// A required response field with a doc.
fn out(name: &str, doc: &str, ty: Value) -> Value {
    let mut v = f(name, ty, None, Some(true));
    v["doc"] = json!(doc);
    v
}

fn t(name: &str, direction: &str, fields: Vec<Value>) -> Value {
    json!({ "name": name, "direction": { "value": direction }, "fields": fields })
}

/// A const-tagged member: `type` is `"<tag>"` in responses.
fn tagged(name: &str, tag: &str) -> Value {
    let mut ty = f("type", prim("string"), None, Some(true));
    ty["response"]["constant"] = json!({ "value": tag });
    t(
        name,
        "response",
        vec![ty, f("id", prim("int64"), None, Some(true))],
    )
}

const TWINS: [&str; 5] = [
    "AcceptedGiftTypes",
    "ChatAdministratorRights",
    "LinkPreviewOptions",
    "MessageEntity",
    "SwitchInlineQueryChosenChat",
];

fn merged() -> Ir {
    let mut types = vec![
        t(
            "Update",
            "response",
            vec![
                f("update_id", prim("int64"), None, Some(true)),
                f("message", r("Message"), None, Some(false)),
            ],
        ),
        t(
            "Message",
            "response",
            vec![
                f("message_id", prim("int64"), None, Some(true)),
                f("from", r("User"), None, Some(false)),
                out(
                    "date",
                    "Date the message was sent in Unix time",
                    prim("int32"),
                ),
                out(
                    "edit_date",
                    "Date the message was last edited in Unix time",
                    prim("int32"),
                ),
                f(
                    "dice",
                    json!({ "union": [r("Dice"), r("StakeDice")] }),
                    None,
                    Some(false),
                ),
                f("origin", r("MessageOrigin"), None, Some(false)),
                f(
                    "sender",
                    json!({ "union": [r("User"), r("Dice"), prim("string")] }),
                    None,
                    Some(false),
                ),
                f("kind", r("ChatType"), None, Some(false)),
                f("permissions", r("InputChatPermissions"), None, Some(true)),
                f(
                    "chat_id",
                    json!({ "union": [prim("int64"), prim("string")] }),
                    None,
                    Some(false),
                ),
            ],
        ),
        t(
            "User",
            "both",
            vec![f("id", prim("int64"), Some(true), Some(true))],
        ),
        t(
            "Dice",
            "response",
            vec![f("value", prim("int32"), None, Some(true))],
        ),
        t(
            "StakeDice",
            "response",
            vec![f("value", prim("int32"), None, Some(true))],
        ),
        tagged("MessageOriginUser", "user"),
        tagged("MessageOriginChat", "chat"),
        tagged("ChatMemberOwner", "creator"),
        tagged("ChatMemberLeft", "left"),
        t(
            "ChatPermissions",
            "response",
            vec![
                f("can_send_messages", prim("bool"), None, Some(true)),
                f("can_send_polls", prim("true"), None, Some(true)),
                f("can_pin_messages", prim("bool"), None, Some(false)),
            ],
        ),
        t(
            "InputChatPermissions",
            "request",
            vec![
                f("can_send_messages", prim("bool"), Some(false), None),
                f("can_send_polls", prim("bool"), Some(false), None),
                f("can_send_media_messages", prim("bool"), Some(false), None),
            ],
        ),
        t(
            "BotCommand",
            "response",
            vec![
                f("command", prim("string"), None, Some(true)),
                f("description", prim("string"), None, Some(true)),
            ],
        ),
        t(
            "InputBotCommand",
            "request",
            vec![
                f("command", prim("string"), Some(true), None),
                f("description", prim("string"), Some(true), None),
                json!({ "name": "login_url", "doc": "schema doc", "type": { "value": r("InputBotCommand") },
                        "request": { "required": { "value": false } } }),
            ],
        ),
        t(
            "ManagedBotCreated",
            "response",
            vec![f("bot", r("User"), None, Some(true))],
        ),
        t(
            "UniqueGiftColors",
            "response",
            vec![f("model_custom_emoji_id", prim("string"), None, Some(true))],
        ),
        t(
            "InputMediaPhoto",
            "request",
            vec![f("media", prim("string"), Some(true), None)],
        ),
        t(
            "InputMediaVideo",
            "request",
            vec![f("media", prim("string"), Some(true), None)],
        ),
    ];
    // the rest of the plan's 7 twins; `InputMessageEntity` carries request-side facts `MessageEntity` lacks
    for x in TWINS {
        let mut input = f("value", prim("string"), Some(false), None);
        if x == "MessageEntity" {
            input["values"] = json!({ "value": ["a"] });
            input["constraints"] = json!([{ "value": { "pattern": "^a$" } }]);
        }
        types.push(t(
            x,
            "response",
            vec![f("value", prim("string"), None, Some(true))],
        ));
        types.push(t(&format!("Input{x}"), "request", vec![input]));
    }
    let unions = vec![
        json!({ "name": "MessageOrigin", "members": { "value": ["MessageOriginUser", "MessageOriginChat"] } }),
        json!({ "name": "ChatMember", "members": { "value": ["ChatMemberOwner", "ChatMemberLeft"] },
                "discriminator": { "value": { "field": "status",
                    "mapping": { "creator": "ChatMemberOwner", "left": "ChatMemberLeft" } } } }),
        json!({ "name": "InputMedia", "members": { "value": ["InputMediaPhoto", "InputMediaVideo"] } }),
        json!({ "name": "RichText", "members": { "value": ["MessageOriginUser"] }, "other": [prim("string")] }),
        json!({ "name": "InputRichText", "members": { "value": ["MessageOriginChat", "InputBotCommand"] },
                "other": [prim("string"), { "array": r("InputRichText") }] }),
    ];
    let methods = vec![
        json!({ "name": "sendMediaGroup", "returns": { "value": { "array": r("Message") } },
                "params": [
                    p("chat_id", json!({ "union": [prim("int64"), prim("string")] })),
                    p("media", json!({ "array": { "union": [r("InputMediaPhoto"), r("InputMediaVideo")] } })),
                    json!({ "name": "schedule_date", "doc": "Unix time", "type": { "value": prim("int64") },
                            "required": { "value": false } }),
                ] }),
        json!({ "name": "sendMedia", "returns": { "value": r("Message") },
                "params": [json!({ "name": "media", "type": { "value": r("InputMedia") },
                                   "required": { "value": true } })] }),
        json!({ "name": "getChatMember", "returns": { "value": r("ChatMember") } }),
        json!({ "name": "restrictChatMember", "returns": { "value": prim("true") },
                "params": [json!({ "name": "permissions", "type": { "value": r("InputChatPermissions") },
                                   "required": { "value": true } })] }),
        json!({ "name": "getRichText", "returns": { "value": r("RichText") } }),
    ];
    let ir = json!({
        "header": { "api_version": "10.4", "sources": ["html", "openapi"], "html_only": false },
        "types": types, "methods": methods, "unions": unions,
        "enums": [{ "name": "ChatType", "values": { "value": ["private", "super_group", "superGroup2"] } }],
    });
    serde_json::from_value(ir).unwrap()
}

/// The page: every merged entity but the schema-only twins, and `BotCommand.login_url` documented.
fn page() -> Ir {
    let mut html = merged();
    // documented `Input*` types stay (`InputMediaPhoto`)
    html.types
        .retain(|t| !t.name.starts_with("Input") || t.name.starts_with("InputMedia"));
    html.unions.retain(|u| u.name != "InputRichText");
    let bot_command = html
        .types
        .iter_mut()
        .find(|t| t.name == "BotCommand")
        .unwrap();
    let login: butcher::ir::Field = serde_json::from_value(json!({
        "name": "login_url", "doc": "page doc", "type": { "value": r("BotCommand") }
    }))
    .unwrap();
    bot_command.fields.push(login);
    html
}

const NAMES: &str = r#"
[types.Message]
from = "from_user"

[types.ManagedBotCreated]
bot = "bot_user"
"#;

const UNIONS: &str = r#"
[MessageOrigin]
tag = "type"

[RichText]
rules = [{ member = "MessageOriginUser", field = "id", present = true }]

["Message.dice"]
rules = [{ member = "StakeDice", field = "value", eq = 0 }]

["Message.sender"]
rules = [{ member = "User", field = "id", present = true }]
"#;

fn overlay(name: &str, files: &[(&str, &str)]) -> Overlay {
    let dir = Path::new(env!("CARGO_TARGET_TMPDIR"))
        .join("resolve")
        .join(name);
    let _ = std::fs::remove_dir_all(&dir);
    for (file, text) in files {
        let path = dir.join(file);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }
    std::fs::create_dir_all(&dir).unwrap();
    Overlay::load(&dir).unwrap()
}

/// The fixture overlay plus `extra` files.
fn base(name: &str, extra: &[(&str, &str)]) -> Overlay {
    let mut files = vec![("names.toml", NAMES), ("unions.toml", UNIONS)];
    files.extend_from_slice(extra);
    overlay(name, &files)
}

fn run(overlay: &Overlay) -> Result<Emit, Vec<String>> {
    run_with(overlay, &Helpers::new())
}

fn run_with(overlay: &Overlay, helpers: &Helpers) -> Result<Emit, Vec<String>> {
    resolve(&merged(), &page(), overlay, helpers)
        .map_err(|e| e.iter().map(Error::to_string).collect())
}

fn ok(overlay: &Overlay) -> Emit {
    run(overlay).unwrap_or_else(|e| panic!("{e:#?}"))
}

fn ty<'a>(emit: &'a Emit, name: &str) -> &'a EmitType {
    emit.types.iter().find(|t| t.ty.name == name).unwrap()
}

fn field<'a>(emit: &'a Emit, t: &str, f: &str) -> &'a EmitField {
    ty(emit, t)
        .fields
        .iter()
        .find(|x| x.field.name == f)
        .unwrap()
}

fn names(t: &EmitType) -> Vec<&str> {
    t.fields.iter().map(|f| f.field.name.as_str()).collect()
}

// ---- twins ----

#[test]
fn resolve_twins_are_computed() {
    let emit = ok(&base("twins", &[]));
    let twins: Vec<(&str, &str)> = emit
        .twins
        .iter()
        .map(|t| (t.documented.as_str(), t.input.as_str()))
        .collect();
    assert_eq!(
        twins,
        [
            ("AcceptedGiftTypes", "InputAcceptedGiftTypes"),
            ("BotCommand", "InputBotCommand"),
            ("ChatAdministratorRights", "InputChatAdministratorRights"),
            ("ChatPermissions", "InputChatPermissions"),
            ("LinkPreviewOptions", "InputLinkPreviewOptions"),
            ("MessageEntity", "InputMessageEntity"),
            ("RichText", "InputRichText"),
            (
                "SwitchInlineQueryChosenChat",
                "InputSwitchInlineQueryChosenChat"
            ),
        ]
    );
    // documented `Input*` types (no `X` on the page) are untouched
    assert!(emit.types.iter().any(|t| t.ty.name == "InputMediaPhoto"));
    assert!(
        !emit
            .types
            .iter()
            .any(|t| t.ty.name == "InputChatPermissions")
    );
    assert!(!emit.unions.iter().any(|u| u.union.name == "InputRichText"));
}

#[test]
fn resolve_twin_merge_false_keeps_the_pair() {
    let emit = ok(&base(
        "twins-off",
        &[("twins.toml", "[ChatPermissions]\nmerge = false\n")],
    ));
    assert!(emit.twins.iter().all(|t| t.documented != "ChatPermissions"));
    assert!(
        emit.types
            .iter()
            .any(|t| t.ty.name == "InputChatPermissions")
    );
}

#[test]
fn resolve_twin_union_of_fields_and_dropped() {
    let emit = ok(&base("twins-fields", &[]));
    let perms = ty(&emit, "ChatPermissions");
    // `X`'s fields in order; the request-only field the page lacks is dropped
    assert_eq!(
        names(perms),
        ["can_send_messages", "can_send_polls", "can_pin_messages"]
    );
    let twin = emit
        .twins
        .iter()
        .find(|t| t.documented == "ChatPermissions")
        .unwrap();
    assert_eq!(twin.dropped, ["can_send_media_messages"]);
    // an `InputX`-only field the page documents is appended, with the page doc and refs rewritten
    let login = field(&emit, "BotCommand", "login_url");
    assert_eq!(login.field.doc, "page doc");
    assert_eq!(login.field.ty.value, TypeRef::Ref("BotCommand".to_owned()));
    assert!(!login.required);
    assert_eq!(perms.ty.direction.value, Direction::Both);
}

#[test]
fn resolve_twin_required_only_where_both_require() {
    let emit = ok(&base("twins-required", &[]));
    // ChatPermissions: 3.x parity, all optional
    assert!(
        ty(&emit, "ChatPermissions")
            .fields
            .iter()
            .all(|f| !f.required)
    );
    assert!(field(&emit, "BotCommand", "command").required);
    let emit = ok(&base(
        "twins-override",
        &[(
            "twins.toml",
            "[ChatPermissions.required]\ncan_send_messages = true\n",
        )],
    ));
    assert!(field(&emit, "ChatPermissions", "can_send_messages").required);
}

#[test]
fn resolve_twin_true_widens_to_bool_and_keeps_its_constant() {
    let emit = ok(&base("twins-const", &[]));
    let polls = field(&emit, "ChatPermissions", "can_send_polls");
    assert_eq!(polls.field.ty.value, TypeRef::Prim(Prim::Bool));
    // D118: both sides' facts stay
    assert!(!polls.field.request.as_ref().unwrap().required.value);
    let response = polls.field.response.as_ref().unwrap();
    assert!(response.required.value);
    // the `True` side keeps its constant
    assert_eq!(response.constant.as_ref().unwrap().value, json!(true));
    assert!(polls.field.request.as_ref().unwrap().constant.is_none());
    // the other way round: `True` in requests
    let mut ir = merged();
    for t in ir
        .types
        .iter_mut()
        .filter(|t| t.name.ends_with("ChatPermissions"))
    {
        let polls = t
            .fields
            .iter_mut()
            .find(|f| f.name == "can_send_polls")
            .unwrap();
        let input = t.name.starts_with("Input");
        polls.ty.value = TypeRef::Prim(if input { Prim::True } else { Prim::Bool });
    }
    let emit = run_on(&ir, &base("twins-const-request", &[])).unwrap();
    let polls = field(&emit, "ChatPermissions", "can_send_polls");
    assert_eq!(
        polls
            .field
            .request
            .as_ref()
            .unwrap()
            .constant
            .as_ref()
            .unwrap()
            .value,
        json!(true)
    );
    assert!(polls.field.response.as_ref().unwrap().constant.is_none());
}

#[test]
fn resolve_twin_union_dedup_and_discriminators() {
    // a union listing both `InputX` and `X` keeps `X` once
    let mut ir = merged();
    let media = ir
        .unions
        .iter_mut()
        .find(|u| u.name == "InputMedia")
        .unwrap();
    media
        .members
        .value
        .extend(["InputBotCommand".to_owned(), "BotCommand".to_owned()]);
    let emit = run_on(&ir, &base("twins-dedup", &[])).unwrap();
    let media = emit
        .unions
        .iter()
        .find(|u| u.union.name == "InputMedia")
        .unwrap();
    assert_eq!(
        media.union.members.value,
        ["InputMediaPhoto", "InputMediaVideo", "BotCommand"]
    );

    let disc = |field: &str, pairs: &[(&str, &str)]| {
        let mapping: BTreeMap<String, String> = pairs
            .iter()
            .map(|(k, v)| ((*k).to_owned(), (*v).to_owned()))
            .collect();
        Some(Fact::explicit(Discriminator {
            field: field.to_owned(),
            mapping,
        }))
    };
    let decode = |x, input, name: &str| {
        let mut ir = merged();
        ir.unions
            .iter_mut()
            .find(|u| u.name == "RichText")
            .unwrap()
            .discriminator = x;
        ir.unions
            .iter_mut()
            .find(|u| u.name == "InputRichText")
            .unwrap()
            .discriminator = input;
        let emit = run_on(&ir, &base(name, &[]))
            .map_err(|e| e.iter().map(Error::to_string).collect::<Vec<_>>())?;
        let rich = emit
            .unions
            .into_iter()
            .find(|u| u.union.name == "RichText")
            .unwrap();
        Ok::<_, Vec<String>>(rich.decode.unwrap())
    };
    let user = ("user", "MessageOriginUser");
    let full = [("chat", "MessageOriginChat"), ("bot", "InputBotCommand")];
    // the mappings merge and cover every member
    let merged_tag = decode(disc("type", &[user]), disc("type", &full), "disc-merge").unwrap();
    let Decode::Tag { mapping, .. } = merged_tag else {
        panic!()
    };
    assert_eq!(mapping.len(), 3);
    assert_eq!(mapping["bot"], "BotCommand");
    // a discriminator missing a member, or two tag fields: the `unions.toml` rule decides
    let rules = |d| matches!(d, Ok(Decode::Rules(_)));
    assert!(rules(decode(disc("type", &[user]), None, "disc-partial")));
    assert!(rules(decode(None, disc("type", &full), "disc-input")));
    assert!(rules(decode(
        disc("kind", &[user]),
        disc("type", &full),
        "disc-fields"
    )));
    // one tag value, two members
    let clash = [("user", "MessageOriginChat")];
    assert_eq!(
        decode(disc("type", &[user]), disc("type", &clash), "disc-clash").unwrap_err(),
        ["build: RichText: tag `user` maps to two members"]
    );
    // the clash is the only error: the discriminator stays, no fallback to a missing `unions.toml` rule
    let mut ir = merged();
    ir.unions
        .iter_mut()
        .find(|u| u.name == "RichText")
        .unwrap()
        .discriminator = disc("type", &[user]);
    ir.unions
        .iter_mut()
        .find(|u| u.name == "InputRichText")
        .unwrap()
        .discriminator = disc("type", &clash);
    let unions = UNIONS.replace("[RichText]\nrules = [{ member = \"MessageOriginUser\", field = \"id\", present = true }]\n", "");
    let files = [("names.toml", NAMES), ("unions.toml", unions.as_str())];
    let e = errors(&ir, &overlay("disc-clash-only", &files), &Helpers::new());
    assert_eq!(e, ["build: RichText: tag `user` maps to two members"]);
}

#[test]
fn resolve_twin_stale_overlay_keys_fail() {
    let names = format!("{NAMES}\n[types.InputChatPermissions]\ncan_send_polls = \"polls\"\n");
    let twins = "[ChatPermissions.required]\ncan_send_media_messages = true\n";
    let files = [
        ("names.toml", names.as_str()),
        ("unions.toml", UNIONS),
        ("twins.toml", twins),
    ];
    let e = errors(&merged(), &overlay("twins-stale", &files), &Helpers::new());
    assert_eq!(
        e,
        [
            "build: names.toml: InputChatPermissions: `InputChatPermissions` is merged into `ChatPermissions` (D18): \
             key the entry by `ChatPermissions`",
            "build: twins.toml: ChatPermissions.required.can_send_media_messages: no such field after the merge \
             (dropped, or never on either shape)",
        ]
    );
    // an inline-union key and a rule member naming `InputX`; overrides on a kept pair and on a union twin
    let unions = format!(
        "{UNIONS}\n[\"InputBotCommand.login_url\"]\nrules = [{{ member = \"InputBotCommand\", field = \"command\", present = true }}]\n"
    );
    let twins = "[LinkPreviewOptions]\nmerge = false\n[LinkPreviewOptions.required]\nvalue = true\n\
                 [RichText.required]\nid = true\n[User]\nmerge = false\n[InputBotCommand]\nmerge = false\n";
    let files = [
        ("names.toml", NAMES),
        ("unions.toml", unions.as_str()),
        ("twins.toml", twins),
    ];
    let e = errors(
        &merged(),
        &overlay("twins-stale-more", &files),
        &Helpers::new(),
    );
    assert_eq!(
        e,
        [
            "build: unions.toml: InputBotCommand.login_url: `InputBotCommand` is merged into `BotCommand` (D18): \
             key the entry by `BotCommand.login_url`",
            "build: unions.toml: InputBotCommand.login_url: rule member `InputBotCommand` is merged into \
             `BotCommand` (D18)",
            "build: twins.toml: InputBotCommand: no effect: `InputBotCommand` has no schema-only twin \
             `InputInputBotCommand`",
            "build: twins.toml: LinkPreviewOptions.required: no effect: not a merged type twin",
            "build: twins.toml: RichText.required: no effect: not a merged type twin",
            "build: twins.toml: User: no effect: `User` has no schema-only twin `InputUser`",
        ]
    );
}

#[test]
fn resolve_twin_keeps_request_side_values_and_constraints() {
    let emit = ok(&base("twins-facts", &[]));
    let value = &field(&emit, "MessageEntity", "value").field;
    assert_eq!(value.values.as_ref().unwrap().value, [json!("a")]);
    assert_eq!(value.constraints.len(), 1);
    let mut ir = merged();
    let x = ir
        .types
        .iter_mut()
        .find(|t| t.name == "MessageEntity")
        .unwrap();
    x.fields[0].values = Some(butcher::ir::Fact::explicit(vec![json!("b")]));
    x.fields[0].constraints = value.constraints.clone();
    // equal value sets on both sides merge
    let mut same = ir.clone();
    let x = same
        .types
        .iter_mut()
        .find(|t| t.name == "MessageEntity")
        .unwrap();
    x.fields[0].values = Some(butcher::ir::Fact::explicit(vec![json!("a")]));
    assert!(run_on(&same, &base("twins-same", &[])).is_ok());
    let e = errors(&ir, &base("twins-values", &[]), &Helpers::new());
    assert_eq!(
        e,
        [
            "build: MessageEntity.value: twin field value sets differ in `MessageEntity` and `InputMessageEntity`"
        ]
    );
}

#[test]
fn resolve_twin_refs_are_rewritten() {
    let emit = ok(&base("twins-refs", &[]));
    let param = &emit
        .methods
        .iter()
        .find(|m| m.method.name == "restrictChatMember")
        .unwrap()
        .params[0];
    assert_eq!(
        param.param.ty.value,
        TypeRef::Ref("ChatPermissions".to_owned())
    );
    let rich = emit
        .unions
        .iter()
        .find(|u| u.union.name == "RichText")
        .unwrap();
    // members and other members added, refs to twins rewritten
    assert_eq!(
        rich.union.members.value,
        ["MessageOriginUser", "MessageOriginChat", "BotCommand"]
    );
    let array = TypeRef::Array(Box::new(TypeRef::Ref("RichText".to_owned())));
    assert_eq!(rich.union.other, [TypeRef::Prim(Prim::String), array]);
}

#[test]
fn resolve_twin_type_mismatch_fails() {
    let mut ir = merged();
    let input = ir
        .types
        .iter_mut()
        .find(|t| t.name == "InputBotCommand")
        .unwrap();
    input.fields[0].ty.value = TypeRef::Prim(Prim::Int64);
    let errors = resolve(&ir, &page(), &base("twins-mismatch", &[]), &Helpers::new()).unwrap_err();
    assert!(
        errors[0]
            .to_string()
            .contains("BotCommand.command: twin field types differ")
    );
}

#[test]
fn resolve_twin_kind_mismatch_fails() {
    let mut ir = merged();
    ir.unions.retain(|u| u.name != "InputRichText");
    let mut input = ir.types[0].clone();
    "InputRichText".clone_into(&mut input.name);
    ir.types.push(input);
    let errors = resolve(&ir, &page(), &base("twins-kind", &[]), &Helpers::new()).unwrap_err();
    assert!(
        errors[0]
            .to_string()
            .contains("InputRichText: twin of `RichText`, but not both")
    );
}

// ---- names ----

#[test]
fn resolve_names_rename_and_parity() {
    let emit = ok(&base("names", &[]));
    assert_eq!(field(&emit, "Message", "from").python, "from_user");
    assert_eq!(field(&emit, "ManagedBotCreated", "bot").python, "bot_user");
    assert_eq!(
        field(&emit, "UniqueGiftColors", "model_custom_emoji_id").python,
        "model_custom_emoji_id"
    );
    assert!(
        ty(&emit, "Message").ty.fields.is_empty(),
        "fields moved out of `ty`"
    );
    assert!(
        emit.methods.iter().all(|m| m.method.params.is_empty()),
        "params moved out of `method`"
    );
}

#[test]
fn resolve_names_reserved_set() {
    assert_eq!(
        BASE_RESERVED,
        [
            "bot",
            "raw",
            "raw_json",
            "to_json",
            "to_dict",
            "from_json",
            "from_dict",
            "replace",
            "as_",
            "model_dump",
            "model_dump_json",
            "model_validate",
            "model_validate_json",
            "model_copy",
            "model_extra",
            "model_fields",
        ]
    );
    assert_eq!(UPDATE_RESERVED, ["event_type", "event"]);
}

fn with_field(t: &str, name: &str) -> Ir {
    let mut ir = merged();
    let ty = ir.types.iter_mut().find(|x| x.name == t).unwrap();
    let mut new = ty.fields[0].clone();
    name.clone_into(&mut new.name);
    ty.fields.push(new);
    ir
}

fn errors(ir: &Ir, overlay: &Overlay, helpers: &Helpers) -> Vec<String> {
    resolve(ir, &page(), overlay, helpers)
        .unwrap_err()
        .iter()
        .map(Error::to_string)
        .collect()
}

#[test]
fn resolve_names_new_collision_fails() {
    let overlay = base("names-raw", &[]);
    let e = errors(&with_field("Message", "raw"), &overlay, &Helpers::new());
    assert_eq!(
        e,
        ["build: Message.raw: collision with reserved name `raw`; add a rename to names.toml"]
    );
    let e = errors(
        &with_field("Update", "event_type"),
        &overlay,
        &Helpers::new(),
    );
    assert!(e[0].contains("Update.event_type: collision with reserved name `event_type`"));
    // `event` is reserved on `Update` only
    assert!(run_on(&with_field("Message", "event"), &overlay).is_ok());
    // shortcut names and `*_ext.pyi` helpers of the same type
    let shortcuts = base(
        "names-shortcut",
        &[("shortcuts/Message.toml", "[answer]\nhandwritten = true\n")],
    );
    let e = errors(
        &with_field("Message", "answer"),
        &shortcuts,
        &Helpers::new(),
    );
    assert!(e[0].contains("Message.answer: collision with reserved name `answer`"));
    let helpers: Helpers = BTreeMap::from([(
        "Message".to_owned(),
        BTreeMap::from([("chat_ref".to_owned(), TypeRef::Prim(Prim::String))]),
    )]);
    let e = errors(&with_field("Message", "chat_ref"), &overlay, &helpers);
    assert!(e[0].contains("collision with reserved name `chat_ref`"));
}

fn run_on(ir: &Ir, overlay: &Overlay) -> Result<Emit, Vec<Error>> {
    resolve(ir, &page(), overlay, &Helpers::new())
}

#[test]
fn resolve_names_keyword_and_duplicate_fail() {
    let e = errors(
        &merged(),
        &overlay("names-none", &[("unions.toml", UNIONS)]),
        &Helpers::new(),
    );
    assert!(
        e.iter()
            .any(|e| e.contains("Message.from: `from` is not a Python identifier"))
    );
    assert!(
        e.iter()
            .any(|e| e.contains("ManagedBotCreated.bot: collision with reserved name `bot`"))
    );
    let dup =
        "[types.Message]\nfrom = \"message_id\"\n\n[types.ManagedBotCreated]\nbot = \"bot_user\"\n";
    let e = errors(
        &merged(),
        &overlay("names-dup", &[("names.toml", dup), ("unions.toml", UNIONS)]),
        &Helpers::new(),
    );
    assert_eq!(
        e,
        ["build: Message.from: Python name `message_id` is also the name of `message_id`"]
    );
    let param = "[methods.sendMediaGroup]\nmedia = \"class\"\n";
    let mut names = NAMES.to_owned();
    names.push_str(param);
    let e = errors(
        &merged(),
        &overlay(
            "names-param",
            &[("names.toml", &names), ("unions.toml", UNIONS)],
        ),
        &Helpers::new(),
    );
    assert!(e[0].contains("sendMediaGroup.media: `class` is not a Python identifier"));
}

// ---- unions ----

#[test]
fn resolve_unions_classified() {
    let emit = ok(&base("unions", &[]));
    let get = |n: &str| emit.unions.iter().find(|u| u.union.name == n).unwrap();
    // request-only: no decode, no common fields (no `Unknown`)
    let media = get("InputMedia");
    assert!(!media.decoded && media.decode.is_none() && media.common.is_empty());
    // reachable from `returns`
    let member = get("ChatMember");
    assert!(member.decoded);
    assert_eq!(
        member.decode,
        Some(Decode::Tag {
            field: "status".to_owned(),
            mapping: BTreeMap::from([
                ("creator".to_owned(), "ChatMemberOwner".to_owned()),
                ("left".to_owned(), "ChatMemberLeft".to_owned()),
            ]),
        })
    );
    // reachable from a response type's field; `tag` mapping built from the members' constants
    let origin = get("MessageOrigin");
    assert!(origin.decoded);
    assert_eq!(
        origin.decode,
        Some(Decode::Tag {
            field: "type".to_owned(),
            mapping: BTreeMap::from([
                ("chat".to_owned(), "MessageOriginChat".to_owned()),
                ("user".to_owned(), "MessageOriginUser".to_owned()),
            ]),
        })
    );
    let common: Vec<(&str, bool)> = origin
        .common
        .iter()
        .map(|c| (c.name.as_str(), c.required))
        .collect();
    assert_eq!(common, [("type", true), ("id", true)]);
    // a member that is not a named type: no common fields
    let rich = get("RichText");
    assert!(matches!(rich.decode, Some(Decode::Rules(ref r)) if r.len() == 1));
    assert!(rich.common.is_empty());
}

#[test]
fn resolve_unions_inline() {
    let emit = ok(&base("unions-inline", &[]));
    let keys: Vec<(String, bool)> = emit
        .inline_unions
        .iter()
        .map(|u| (format!("{}.{}", u.owner, u.field), u.decoded))
        .collect();
    // primitive inline unions (`chat_id`) are not listed; a param is request-only
    assert_eq!(
        keys,
        [
            ("Message.dice".to_owned(), true),
            ("Message.sender".to_owned(), true),
            ("sendMediaGroup.media".to_owned(), false)
        ]
    );
    let dice = &emit.inline_unions[0];
    assert!(matches!(dice.decode, Some(Decode::Rules(_))));
    assert_eq!(dice.common.len(), 1);
    // a primitive member: no common fields
    assert!(emit.inline_unions[1].common.is_empty());
    assert!(emit.inline_unions[2].decode.is_none());
}

#[test]
fn resolve_unions_undiscriminated_decoded_without_rule_fails() {
    let e = errors(
        &merged(),
        &overlay("unions-none", &[("names.toml", NAMES)]),
        &Helpers::new(),
    );
    let message =
        "decoded union without a discriminator; add a `tag` or `rules` to unions.toml (D107)";
    assert_eq!(
        e,
        [
            format!("build: MessageOrigin: {message}"),
            format!("build: RichText: {message}"),
            format!("build: Message.dice: {message}"),
            format!("build: Message.sender: {message}"),
        ]
    );
}

#[test]
fn resolve_unions_empty_rule_is_no_rule() {
    let unions = UNIONS.replace("[MessageOrigin]\ntag = \"type\"", "[MessageOrigin]");
    let files = [("names.toml", NAMES), ("unions.toml", unions.as_str())];
    let e = errors(&merged(), &overlay("unions-empty", &files), &Helpers::new());
    assert_eq!(
        e,
        [
            "build: MessageOrigin: decoded union without a discriminator; add a `tag` or `rules` to unions.toml (D107)"
        ]
    );
}

#[test]
fn resolve_unions_tag_and_rules_fail() {
    let unions = UNIONS.replace(
        "[MessageOrigin]\ntag = \"type\"",
        "[MessageOrigin]\ntag = \"type\"\nrules = [{ member = \"MessageOriginUser\", field = \"id\", present = true }]",
    );
    let files = [("names.toml", NAMES), ("unions.toml", unions.as_str())];
    let e = errors(&merged(), &overlay("unions-both", &files), &Helpers::new());
    assert_eq!(
        e,
        ["build: MessageOrigin: unions.toml: needs exactly one of `tag`, `rules`"]
    );
    // also on a union the schema discriminates
    let both = format!(
        "{UNIONS}\n[ChatMember]\ntag = \"type\"\nrules = [{{ member = \"ChatMemberLeft\", field = \"id\", present = true }}]\n"
    );
    let files = [("names.toml", NAMES), ("unions.toml", both.as_str())];
    let e = errors(
        &merged(),
        &overlay("unions-both-disc", &files),
        &Helpers::new(),
    );
    assert_eq!(
        e,
        ["build: ChatMember: unions.toml: needs exactly one of `tag`, `rules`"]
    );
}

#[test]
fn resolve_unions_boolean_tag_is_not_single_valued() {
    let mut ir = merged();
    for t in ir
        .types
        .iter_mut()
        .filter(|t| t.name.starts_with("MessageOrigin"))
    {
        let tag = t.fields.iter_mut().find(|f| f.name == "type").unwrap();
        tag.ty.value = TypeRef::Prim(Prim::Bool);
    }
    let e = errors(&ir, &base("unions-bool", &[]), &Helpers::new());
    assert_eq!(
        e,
        [
            "build: MessageOrigin: member `MessageOriginUser` has no single-valued field `type`",
            "build: MessageOrigin: member `MessageOriginChat` has no single-valued field `type`",
        ]
    );
}

#[test]
fn resolve_unions_tag_errors() {
    let unions = UNIONS.replace("tag = \"type\"", "tag = \"id\"");
    let e = errors(
        &merged(),
        &overlay(
            "unions-tag",
            &[("names.toml", NAMES), ("unions.toml", &unions)],
        ),
        &Helpers::new(),
    );
    assert_eq!(
        e,
        [
            "build: MessageOrigin: member `MessageOriginUser` has no single-valued field `id`",
            "build: MessageOrigin: member `MessageOriginChat` has no single-valued field `id`",
        ]
    );
    // two members with one tag value; a one-value inline set counts as single-valued, an integer too
    let mut ir = merged();
    for t in ir
        .types
        .iter_mut()
        .filter(|t| t.name.starts_with("MessageOrigin"))
    {
        t.fields[0].response.as_mut().unwrap().constant = None;
        t.fields[0].values = Some(butcher::ir::Fact::explicit(vec![json!(1)]));
    }
    let e = errors(&ir, &base("unions-dup", &[]), &Helpers::new());
    assert_eq!(
        e,
        ["build: MessageOrigin: `type` = `1` in both `MessageOriginUser` and `MessageOriginChat`"]
    );
}

#[test]
fn resolve_unions_common_field_named_decode_error_fails() {
    let user = "\n[types.MessageOriginUser]\nid = \"decode_error\"\n";
    let chat = "\n[types.MessageOriginChat]\nid = \"decode_error\"\n";
    let run = |name: &str, names: String| {
        let files = [("names.toml", names.as_str()), ("unions.toml", UNIONS)];
        errors(&merged(), &overlay(name, &files), &Helpers::new())
    };
    assert_eq!(
        run("unions-decode-error", format!("{NAMES}{user}{chat}")),
        [
            "build: MessageOrigin.id: collision with reserved name `decode_error`; add a rename to names.toml"
        ]
    );
    // a common field must have one Python name
    assert_eq!(
        run("unions-python", format!("{NAMES}{user}")),
        ["build: MessageOrigin.id: common field is `decode_error` in one member, `id` in another"]
    );
}

#[test]
fn resolve_unions_common_fields_are_response_fields() {
    let mut ir = merged();
    for t in ir
        .types
        .iter_mut()
        .filter(|t| t.name.starts_with("MessageOrigin"))
    {
        // `id`: request-only in one member; `type`: optional in one member's responses
        let id = t.fields.iter_mut().find(|f| f.name == "id").unwrap();
        if t.name == "MessageOriginUser" {
            id.request = id.response.take();
            t.fields[0].response.as_mut().unwrap().required.value = false;
        }
    }
    let emit = run_on(&ir, &base("unions-response", &[])).unwrap();
    let origin = emit
        .unions
        .iter()
        .find(|u| u.union.name == "MessageOrigin")
        .unwrap();
    let common: Vec<(&str, bool)> = origin
        .common
        .iter()
        .map(|c| (c.name.as_str(), c.required))
        .collect();
    assert_eq!(common, [("type", false)]);
}

// ---- datetime, enums, dsl ----

#[test]
fn resolve_datetime_listed_and_warned() {
    let datetime =
        "[types]\nMessage = [\"date\"]\n\n[methods]\nsendMediaGroup = [\"schedule_date\"]\n";
    let emit = ok(&base("datetime", &[("datetime.toml", datetime)]));
    assert!(field(&emit, "Message", "date").datetime);
    assert!(!field(&emit, "Message", "edit_date").datetime);
    let send = emit
        .methods
        .iter()
        .find(|m| m.method.name == "sendMediaGroup")
        .unwrap();
    assert!(
        send.params
            .iter()
            .find(|p| p.param.name == "schedule_date")
            .unwrap()
            .datetime
    );
    assert_eq!(
        emit.warnings,
        ["Message.edit_date: an integer documented as Unix time is not in datetime.toml"]
    );
    let emit = ok(&base("datetime-none", &[]));
    assert_eq!(emit.warnings.len(), 3);
}

#[test]
fn resolve_enums_named() {
    let files = [
        (
            "enums/Status.toml",
            "[parse]\ntype = \"Message\"\nfield = \"date\"\nregexp = '(\\w+) time'\n\n[static]\nOTHER = \"other\"\n",
        ),
        (
            "enums/Kind.toml",
            "[multi_parse]\nfield = \"edit_date\"\nregexp = 'in (\\w+)'\ntypes = [\"Message\"]\n",
        ),
        (
            "enums/UpdateType.toml",
            "[extract]\ntype = \"Update\"\nexclude = [\"update_id\"]\n",
        ),
        (
            "enums/Param.toml",
            "[parse]\nmethod = \"sendMediaGroup\"\nfield = \"schedule_date\"\nregexp = 'Unix'\n",
        ),
    ];
    let emit = ok(&base("enums", &files));
    let get = |n: &str| {
        let e = emit.enums.iter().find(|e| e.name == n).unwrap();
        e.members
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect::<Vec<_>>()
    };
    let s = |k: &str, v: &str| (k.to_owned(), json!(v));
    assert_eq!(
        get("ChatType"),
        [
            s("PRIVATE", "private"),
            s("SUPER_GROUP", "super_group"),
            s("SUPER_GROUP2", "superGroup2")
        ]
    );
    assert_eq!(get("Status"), [s("UNIX", "Unix"), s("OTHER", "other")]);
    assert_eq!(get("Kind"), [s("UNIX", "Unix")]);
    assert_eq!(get("UpdateType"), [s("MESSAGE", "message")]);
    assert_eq!(get("Param"), [s("UNIX", "Unix")]);
}

#[test]
fn resolve_enums_errors() {
    let files = [
        ("enums/ContentType.toml", "[static]\nTEXT = \"text\"\n"),
        (
            "enums/Bad.toml",
            "[parse]\ntype = \"Message\"\nfield = \"nope\"\nregexp = 'x'\n",
        ),
        (
            "enums/Regex.toml",
            "[parse]\ntype = \"Message\"\nfield = \"date\"\nregexp = '('\n",
        ),
        (
            "enums/Empty.toml",
            "[multi_parse]\nfield = \"date\"\nregexp = 'zzz'\ntypes = [\"Message\", \"Nope\"]\n",
        ),
        ("enums/Gone.toml", "[extract]\ntype = \"Nope\"\n"),
        (
            "enums/Clash.toml",
            "[static]\nMESSAGE = 1\n\n[extract]\ntype = \"Update\"\n",
        ),
    ];
    let mut ir = merged();
    ir.enums[0].values.value = vec![json!("a-b"), json!("a_b"), json!("a_b"), json!(1)];
    let mut e = errors(&ir, &base("enums-bad", &files), &Helpers::new());
    e.sort();
    assert_eq!(
        e,
        [
            "build: ChatType: `\"a_b\"` and `\"a-b\"` both name `A_B`",
            "build: enums/Bad.toml: no field or param `Message.nope`",
            "build: enums/Clash.toml: member `MESSAGE` is defined twice",
            "build: enums/ContentType.toml: `ContentType` is removed in 4.0 (11 §1): delete the file",
            "build: enums/Empty.toml: `zzz` finds nothing in `Message.date`",
            "build: enums/Empty.toml: no field or param `Nope.date`",
            "build: enums/Gone.toml: no type `Nope`",
            "build: enums/Regex.toml: bad regexp `(`: regex parse error:\n    (\n    ^\nerror: unclosed group",
        ]
    );
}

#[test]
fn resolve_runs_the_dsl_on_merged_twins() {
    let shortcut =
        "[pin]\nmethod = \"restrictChatMember\"\nfill = { permissions = \"self.permissions\" }\n";
    let emit = ok(&base("dsl", &[("shortcuts/Message.toml", shortcut)]));
    assert_eq!(emit.shortcuts.len(), 1);
    let bad = "[pin]\nmethod = \"nope\"\n";
    let e = run(&base("dsl-bad", &[("shortcuts/Message.toml", bad)])).unwrap_err();
    assert!(e[0].contains("shortcuts/Message.toml"), "{e:#?}");
}

// ---- live ----

/// Live counts on the cached 10.4 pair (the C-08 real-data check: page sha256 `a4b4d089…`, schema `3139e8d5…`):
/// `BUTCHER_LIVE=1 cargo test -p butcher resolve_counts -- --ignored`; `BUTCHER_CACHE=<dir>` overrides the cache.
#[test]
#[ignore = "needs a cached fetch of the 10.4 page and schema: BUTCHER_LIVE=1"]
fn resolve_counts() {
    if std::env::var_os("BUTCHER_LIVE").is_none() {
        return;
    }
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let cache =
        std::env::var_os("BUTCHER_CACHE").map_or_else(|| root.join(DEFAULT_CACHE), PathBuf::from);
    let fetched = Fetched::load(&cache).unwrap();
    let blob = |sha: &Option<String>| cache.join(sha.as_ref().unwrap());
    let page_path = blob(&fetched.sources.html.sha256);
    let text = std::fs::read_to_string(&page_path).unwrap();
    let page = html::parse(
        html::Page {
            path: &page_path,
            text: &text,
        },
        None,
        &BTreeMap::new(),
    )
    .unwrap_or_else(|e| panic!("{e:?}"));
    let schema = openapi::parse(&blob(&fetched.sources.openapi.as_ref().unwrap().sha256))
        .unwrap()
        .ir;
    assert_eq!(schema.header.api_version, "10.4");
    // every disagreement pinned to the schema, as C-08's real-data check does
    let report = merge::merge(&page, &schema, None, &Pins::new()).unwrap_err();
    let pins: Pins = report
        .disagreements
        .iter()
        .filter(|d| d.class != Class::Doc)
        .map(|d| (d.path.clone(), Side::Openapi))
        .collect();
    let (ir, _) = merge::merge(&page, &schema, None, &pins).unwrap();

    let e: Vec<String> = resolve(&ir, &page, &Overlay::default(), &Helpers::new())
        .unwrap_err()
        .iter()
        .map(Error::to_string)
        .collect();
    let collisions: Vec<&str> = e
        .iter()
        .filter(|x| x.contains("keyword") || x.contains("reserved"))
        .map(|x| x.trim_start_matches("build: ").split(':').next().unwrap())
        .collect();
    assert_eq!(collisions.len(), 16, "{collisions:#?}");
    assert!(
        collisions.contains(&"ManagedBotCreated.bot")
            && collisions.contains(&"ManagedBotUpdated.bot")
    );
    let undiscriminated: Vec<&str> = e
        .iter()
        .filter(|x| x.contains("without a discriminator"))
        .map(|x| x.trim_start_matches("build: ").split(':').next().unwrap())
        .collect();
    let named: Vec<&str> = undiscriminated
        .iter()
        .copied()
        .filter(|x| !x.contains('.'))
        .collect();
    assert_eq!(
        named,
        ["MaybeInaccessibleMessage", "RichText", "TransactionPartner"]
    );
    let inline: Vec<&str> = undiscriminated
        .iter()
        .copied()
        .filter(|x| x.contains('.'))
        .collect();
    assert_eq!(
        inline,
        [
            "Update.callback_query",
            "Update.widget_query",
            "ChatFullInfo.accepted_gift_types",
            "Message.dice",
            "Message.gift",
            "ExternalReplyInfo.dice",
            "ProximityAlertTriggered.traveler",
            "ProximityAlertTriggered.watcher",
        ]
    );

    // the renames and empty rules those errors ask for make it pass
    let mut overlay = Overlay::default();
    for at in &collisions {
        let (t, f) = at.split_once('.').unwrap();
        let py = if f == "from" { "from_user" } else { "bot_user" };
        overlay
            .names
            .types
            .entry(t.to_owned())
            .or_default()
            .insert(f.to_owned(), py.to_owned());
    }
    for u in &undiscriminated {
        // a placeholder rule: an empty entry does not count as one
        let rule = Rule {
            member: String::new(),
            field: String::new(),
            eq: None,
            ne: None,
            present: true,
            absent: false,
        };
        let rules = vec![rule];
        overlay
            .unions
            .insert((*u).to_owned(), UnionRule { tag: None, rules });
    }
    let emit = resolve(&ir, &page, &overlay, &Helpers::new()).unwrap_or_else(|e| panic!("{e:#?}"));
    assert_eq!(emit.twins.len(), 39);
    let documented: Vec<&str> = emit.twins.iter().map(|t| t.documented.as_str()).collect();
    for x in TWINS.iter().chain(&["BotCommand", "ChatPermissions"]) {
        assert!(documented.contains(x), "{x}");
    }
    let dropped: Vec<(&str, &Vec<String>)> = emit
        .twins
        .iter()
        .filter(|t| !t.dropped.is_empty())
        .map(|t| (t.documented.as_str(), &t.dropped))
        .collect();
    assert_eq!(
        dropped,
        [(
            "ChatPermissions",
            &vec!["can_send_media_messages".to_owned()]
        )]
    );
    let perms = emit
        .types
        .iter()
        .find(|t| t.ty.name == "ChatPermissions")
        .unwrap();
    assert!(perms.fields.iter().all(|f| !f.required));
    assert!(
        !emit
            .types
            .iter()
            .any(|t| t.ty.name.starts_with("Input") && t.ty.section.is_none())
    );
    let ok = emit
        .types
        .iter()
        .find(|t| t.ty.name == "UniqueGiftColors")
        .unwrap();
    assert!(
        ok.fields
            .iter()
            .any(|f| f.python == "model_custom_emoji_id")
    );
    let request_only = |n: &str| emit.unions.iter().any(|u| u.union.name == n && !u.decoded);
    assert!(request_only("InputMessageContent") && request_only("InlineQueryResult"));
}

#[test]
fn resolve_overlay_check_accepts_inline_union_keys() {
    let ir = merged();
    assert!(base("check-ok", &[]).check(&ir).is_empty());
    let bad = r#"
["Message.date"]
tag = "type"

["Nope.dice"]
tag = "type"

["Message.dice"]
rules = [{ member = "User", field = "id", present = true }, { member = "Dice", field = "nope", absent = true }]
"#;
    let e: Vec<String> = overlay("check-bad", &[("unions.toml", bad)])
        .check(&ir)
        .iter()
        .map(|e| {
            e.to_string()
                .rsplit_once("unions.toml: ")
                .unwrap()
                .1
                .to_owned()
        })
        .collect();
    assert_eq!(
        e,
        [
            "Message.date: not an inline union of two or more types",
            "Message.dice.rules[0].member: no member `User`",
            "Message.dice.rules[1].field: no field on any member of `Message.dice`: `nope`",
            "Nope.dice: no type `Nope`",
        ]
    );
}

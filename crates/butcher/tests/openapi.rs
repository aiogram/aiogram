// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used, clippy::panic)]

//! The OpenAPI adapter (plan C-04) on hand-written excerpts (`fixtures/openapi/api.json`, same policy as C-03) and,
//! behind `BUTCHER_LIVE=1`, the counts of a pinned 10.4 schema.

use std::path::{Path, PathBuf};

use butcher::Error;
use butcher::fetch::{DEFAULT_CACHE, Fetched};
use butcher::ir::{Constraint, Direction, Ir, Prim, TypeRef, Usage};
use butcher::sources::openapi::{Parsed, from_str, parse};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const INPUT: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/tests/fixtures/openapi/api.json"
);
const EXPECTED: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/tests/fixtures/openapi/ir.openapi.json"
);

/// The document `openapi_counts` counts: `corefork.telegram.org/bots/api.json` on 2026-12-05 (Bot API 10.4).
const PINNED_URL: &str =
    "https://web.archive.org/web/20261205163303id_/https://corefork.telegram.org/bots/api.json";
const PINNED_SHA256: &str = "3139e8d5ee5c6d1e69f671b469dd243a2364922912004085f8d13adf8d2d37b4";

fn fixture() -> Parsed {
    parse(Path::new(INPUT)).unwrap()
}

fn ty<'a>(ir: &'a Ir, name: &str) -> &'a butcher::ir::Type {
    ir.types.iter().find(|t| t.name == name).unwrap()
}

fn field<'a>(ir: &'a Ir, ty_name: &str, name: &str) -> &'a butcher::ir::Field {
    ty(ir, ty_name)
        .fields
        .iter()
        .find(|f| f.name == name)
        .unwrap()
}

fn required(usage: &Option<Usage>) -> Option<bool> {
    usage.as_ref().map(|u| u.required.value)
}

#[test]
fn openapi_fixture_output_is_byte_identical() {
    let a = fixture();
    let json = a.ir.to_json().unwrap();
    assert_eq!(json, fixture().ir.to_json().unwrap());
    if std::env::var_os("BUTCHER_BLESS").is_some() {
        std::fs::write(EXPECTED, &json).unwrap();
    }
    assert_eq!(json, std::fs::read_to_string(EXPECTED).unwrap());
    let path = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("openapi-rt.json");
    a.ir.write(&path).unwrap();
    assert_eq!(Ir::load(&path).unwrap(), a.ir);
}

#[test]
fn openapi_fixture_warnings() {
    let at = |m: &str, p: &str| format!("{m} (first at `{p}`)");
    let drop = |what: &str, p: &str| at(&format!("{what} dropped: the IR has no slot"), p);
    let s = "/components/schemas";
    assert_eq!(
        fixture().warnings,
        [
            at(
                "`Orphan` is reached by no method, webhook or error response",
                &format!("{s}/Orphan")
            ),
            drop(
                "`contentEncoding`",
                &format!("{s}/Orphan/properties/code/contentEncoding")
            ),
            drop(
                "`deprecated`",
                &format!("{s}/Message/properties/count/deprecated")
            ),
            drop(
                "`multipleOf`",
                &format!("{s}/StakeDice/properties/stake/multipleOf")
            ),
            drop(
                "alternative constraints (`anyOf` of constraint-only schemas)",
                &format!("{s}/SendPhotoParams/properties/live_period/anyOf")
            ),
            drop(
                "conditional constraints (`if` / `then` / `else`)",
                &format!("{s}/SendPhotoParams/allOf/0")
            ),
            drop(
                "constraints of array items",
                &format!("{s}/SendPhotoParams/properties/message_ids/items")
            ),
            drop(
                "exactly-one-of field groups (`oneOf` of `required`)",
                &format!("{s}/InlineKeyboardButton/allOf/0")
            ),
            at(
                "unknown keyword `x-telegram-note` ignored",
                &format!("{s}/Message/properties/text/x-telegram-note")
            ),
        ]
    );
}

/// D118: the twins stay separate entities, each with the requiredness of its own direction.
#[test]
fn openapi_twins_keep_per_direction_requiredness() {
    let ir = fixture().ir;
    let output = field(&ir, "ChatPermissions", "can_send_messages");
    assert_eq!(
        ty(&ir, "ChatPermissions").direction.value,
        Direction::Response
    );
    assert_eq!(
        (required(&output.request), required(&output.response)),
        (None, Some(true))
    );
    let input = field(&ir, "InputChatPermissions", "can_send_messages");
    assert_eq!(
        ty(&ir, "InputChatPermissions").direction.value,
        Direction::Request
    );
    assert_eq!(
        (required(&input.request), required(&input.response)),
        (Some(false), None)
    );
    let both = field(&ir, "LinkPreviewOptions", "url");
    assert_eq!(
        (required(&both.request), required(&both.response)),
        (Some(false), Some(false))
    );
}

#[test]
fn openapi_directions() {
    let ir = fixture().ir;
    let direction = |name| ty(&ir, name).direction.value;
    // the webhook body is incoming; the webhook reply (`SetChatPermissionsParams`) is never read
    assert_eq!(direction("Update"), Direction::Response);
    // reached only through an error envelope
    assert_eq!(direction("ResponseParameters"), Direction::Response);
    // through a union's `other` member
    assert_eq!(direction("RichTextBold"), Direction::Response);
    // through an inlined alias
    assert_eq!(direction("ForceReply"), Direction::Request);
    assert_eq!(direction("InputFile"), Direction::Request);
    assert_eq!(direction("LinkPreviewOptions"), Direction::Both);
    assert_eq!(direction("Orphan"), Direction::Both);
    for name in ["SendPhotoParams", "BadRequest", "ChatId", "ReplyMarkup"] {
        assert!(ir.types.iter().all(|t| t.name != name), "{name}");
        assert!(ir.unions.iter().all(|u| u.name != name), "{name}");
    }
}

#[test]
fn openapi_aliases_are_inlined_with_their_constraints() {
    let ir = fixture().ir;
    let send = ir.methods.iter().find(|m| m.name == "sendPhoto").unwrap();
    let param = |name| send.params.iter().find(|p| p.name == name).unwrap();
    let chat_id = param("chat_id");
    assert_eq!(
        chat_id.ty.value,
        TypeRef::Union(vec![
            TypeRef::Prim(Prim::Int64),
            TypeRef::Prim(Prim::String)
        ])
    );
    assert_eq!(chat_id.constraints[0].value, Constraint::MinLength(1));
    assert_eq!(chat_id.doc, "Unique identifier for the target chat");
    let cover = param("cover");
    assert_eq!(
        cover.constraints[0].value,
        Constraint::Pattern("^attach://.".to_owned())
    );
    assert_eq!(
        param("caption_entities").ty.value,
        TypeRef::Array(Box::new(TypeRef::Ref("MessageEntity".to_owned())))
    );
    assert_eq!(
        param("scope").default.as_ref().unwrap().value,
        json!({"is_disabled": true})
    );
}

fn base() -> Value {
    json!({
        "openapi": "3.2.0",
        "info": {"version": "1.0"},
        "paths": {
            "/m": {"post": {
                "operationId": "m",
                "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/MParams"}}}},
                "responses": {
                    "200": {"content": {"application/json": {"schema": {"properties": {"result": {"$ref": "#/components/schemas/T"}}}}}},
                    "400": {"$ref": "#/components/responses/Bad"}
                }
            }}
        },
        "components": {
            "schemas": {
                "T": {"type": "object", "description": "A type.", "properties": {"a": {"type": "string"}}},
                "MParams": {"type": "object", "properties": {"p": {"$ref": "#/components/schemas/T"}}},
                "Bad": {"type": "object", "properties": {"ok": {"type": "boolean", "const": false}}}
            },
            "responses": {
                "Bad": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Bad"}}}}
            }
        }
    })
}

/// `base()` with each `(pointer, value)` set (`None` removes the key); the pointer's parent must exist.
fn patched(patches: &[(&str, Option<Value>)]) -> Value {
    let mut doc = base();
    for (pointer, value) in patches {
        let (parent, key) = pointer.rsplit_once('/').unwrap();
        let key = key.replace("~1", "/").replace("~0", "~");
        let parent = doc.pointer_mut(parent).unwrap().as_object_mut().unwrap();
        match value {
            Some(v) => parent.insert(key, v.clone()),
            None => parent.remove(&key),
        };
    }
    doc
}

fn run(doc: &Value) -> Result<Parsed, Error> {
    from_str(&doc.to_string(), Path::new("api.json"))
}

fn error(doc: &Value) -> (String, String) {
    match run(doc) {
        Err(Error::Parse { path, at, message }) => {
            assert_eq!(path, Path::new("api.json"));
            (at, message)
        }
        Err(e) => panic!("{e}"),
        Ok(_) => panic!("parsed: {doc:#}"),
    }
}

#[test]
fn openapi_base_document_parses() {
    let parsed = run(&base()).unwrap();
    assert!(parsed.warnings.is_empty(), "{:?}", parsed.warnings);
    assert_eq!(parsed.ir.header.api_version, "1.0");
}

#[test]
fn openapi_bad_json() {
    let at = |text: &str| match from_str(text, Path::new("api.json")) {
        Err(Error::Parse { at, message, .. }) => (at, message),
        other => panic!("{:?}", other.map(|p| p.ir)),
    };
    assert!(at("{").1.contains("EOF"));
    assert!(at(r#"{"a": 1, "a": 2}"#).1.contains("duplicate key `a`"));
    assert_eq!(at("[]"), ("".to_owned(), "expected an object".to_owned()));
    assert_eq!(at(r#"{"x": null, "y": 1.5}"#).1, "missing `openapi`");
    assert!(parse(Path::new("/nonexistent/api.json")).is_err());
}

#[test]
fn openapi_old_version_warns() {
    let parsed = run(&patched(&[("/openapi", Some(json!("3.1.0")))])).unwrap();
    assert_eq!(
        parsed.warnings,
        ["OpenAPI 3.1.0, the adapter reads 3.2 (first at `/openapi`)"]
    );
}

const S: &str = "/components/schemas";

/// `(JSON pointer, value)`; `None` removes the key.
type Patch = (String, Option<Value>);
const OP: &str = "/paths/~1m/post";

/// Every error names the schema node with its JSON pointer.
#[test]
fn openapi_errors() {
    let t = |p: &str| format!("{S}/T/properties/a{p}");
    let body = format!("{OP}/requestBody/content/application~1json");
    let ok200 = format!("{OP}/responses/200/content/application~1json/schema");
    let cases: Vec<(Vec<Patch>, String, &str)> = vec![
        // document
        (vec![("/info".into(), None)], "".into(), "missing `info`"),
        (
            vec![("/info/version".into(), None)],
            "/info".into(),
            "missing `version`",
        ),
        (
            vec![("/components/schemas".into(), None)],
            "/components".into(),
            "missing `schemas`",
        ),
        (vec![("/paths".into(), None)], "".into(), "missing `paths`"),
        (
            vec![("/components/schemas".into(), Some(json!([])))],
            "/components/schemas".into(),
            "expected an object",
        ),
        (
            vec![
                ("/x-n".into(), Some(json!(1))),
                ("/allOf".into(), Some(json!([]))),
            ],
            "/allOf".into(),
            "unsupported `allOf` here",
        ),
        // paths and operations
        (
            vec![("/paths/~1m".into(), Some(json!({"summary": "s"})))],
            "/paths/~1m".into(),
            "path item has no `post` operation",
        ),
        (
            vec![(format!("{OP}/operationId"), None)],
            OP.into(),
            "missing `operationId`",
        ),
        (
            vec![(format!("{OP}/description"), Some(json!(1)))],
            format!("{OP}/description"),
            "expected a string",
        ),
        (
            vec![(
                format!("{OP}/requestBody/content/multipart~1form-data"),
                Some(json!({})),
            )],
            format!("{OP}/requestBody/content"),
            "expected exactly one media type",
        ),
        (
            vec![(
                format!("{OP}/requestBody/content"),
                Some(json!({"text/plain": {"schema": {}}})),
            )],
            format!("{OP}/requestBody/content/text~1plain"),
            "unsupported request media type",
        ),
        (
            vec![(format!("{body}/schema/type"), Some(json!("object")))],
            format!("{body}/schema/type"),
            "unsupported `type` here",
        ),
        (
            vec![(format!("{body}/encoding"), Some(json!({})))],
            body.clone(),
            "`encoding` on a JSON body",
        ),
        (
            vec![(format!("{body}/schema/$ref"), Some(json!("other.json#/X")))],
            format!("{body}/schema"),
            "external `$ref` `other.json#/X`",
        ),
        (
            vec![(
                format!("{body}/schema/$ref"),
                Some(json!("#/components/schemas/Nope")),
            )],
            format!("{body}/schema"),
            "unresolved `$ref` `#/components/schemas/Nope`",
        ),
        (
            vec![(
                format!("{body}/schema/$ref"),
                Some(json!("#/components/responses/Bad")),
            )],
            format!("{body}/schema"),
            "`$ref` `#/components/responses/Bad` is not a schema",
        ),
        (
            vec![(
                format!("{body}/schema/$ref"),
                Some(json!("#/info/version/deeper")),
            )],
            format!("{body}/schema"),
            "unresolved `$ref` `#/info/version/deeper`",
        ),
        (
            vec![(format!("{OP}/responses"), None)],
            OP.into(),
            "missing `responses`",
        ),
        (
            vec![(format!("{OP}/responses/200"), None)],
            format!("{OP}/responses"),
            "no `200` response",
        ),
        (
            vec![(
                format!("{OP}/responses/400"),
                Some(json!({"$ref": "#/components/schemas/Bad"})),
            )],
            format!("{OP}/responses/400"),
            "an error response must be a `$ref` to a response component",
        ),
        (
            vec![(
                format!("{OP}/responses/400"),
                Some(json!({"description": "inline"})),
            )],
            format!("{OP}/responses/400"),
            "missing `$ref`",
        ),
        (
            vec![(
                "/components/responses/Bad/content/application~1json/schema".into(),
                Some(json!({})),
            )],
            "/components/responses/Bad/content/application~1json/schema".into(),
            "missing `$ref`",
        ),
        (
            vec![(format!("{OP}/responses/200/content"), Some(json!({})))],
            format!("{OP}/responses/200/content"),
            "missing `application/json`",
        ),
        (
            vec![(format!("{ok200}/properties/result"), None)],
            format!("{ok200}/properties"),
            "missing `result`",
        ),
        (
            vec![(
                format!("{ok200}/properties/result"),
                Some(json!({"type": "string", "maxLength": 1})),
            )],
            format!("{ok200}/properties/result"),
            "a result with constraints or values",
        ),
        (
            vec![(
                format!("{OP}/responses/200/content/application~1json/$ref"),
                Some(json!("#/components/mediaTypes/Nope")),
            )],
            format!("{OP}/responses/200/content/application~1json"),
            "unresolved `$ref` `#/components/mediaTypes/Nope`",
        ),
        // webhooks
        (
            vec![("/webhooks".into(), Some(json!({"u": {"summary": "s"}})))],
            "/webhooks/u".into(),
            "missing `post`",
        ),
        (
            vec![("/webhooks".into(), Some(json!({"u": {"post": {}}})))],
            "/webhooks/u/post".into(),
            "missing `requestBody`",
        ),
        // named schemas
        (
            vec![(format!("{S}/T"), Some(json!({"description": "x"})))],
            format!("{S}/T"),
            "a schema that is neither an object nor a union",
        ),
        (
            vec![(format!("{S}/T/type"), Some(json!("string")))],
            format!("{S}/T/type"),
            "expected `object`",
        ),
        (
            vec![(format!("{S}/T/allOf"), Some(json!([{"required": ["a"]}])))],
            format!("{S}/T/allOf/0"),
            "unsupported `allOf` shape",
        ),
        (
            vec![(
                format!("{S}/T/allOf"),
                Some(json!([{"oneOf": [{"required": ["a"]}], "x": 1}])),
            )],
            format!("{S}/T/allOf/0"),
            "unsupported `allOf` shape",
        ),
        (
            vec![(
                format!("{S}/T/allOf"),
                Some(json!([{"oneOf": [{"properties": {}}]}])),
            )],
            format!("{S}/T/allOf/0"),
            "unsupported `allOf` shape",
        ),
        (
            vec![(format!("{S}/T/required"), Some(json!(["b"])))],
            format!("{S}/T/required"),
            "`b` is not a property",
        ),
        (
            vec![(format!("{S}/T/required"), Some(json!("a")))],
            format!("{S}/T/required"),
            "expected an array",
        ),
        (
            vec![(format!("{S}/T/required"), Some(json!([1])))],
            format!("{S}/T/required/0"),
            "expected a string",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(json!({"description": "u", "oneOf": [], "anyOf": []})),
            )],
            format!("{S}/U"),
            "both `oneOf` and `anyOf`",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(json!({"description": "u", "type": "string", "anyOf": []})),
            )],
            format!("{S}/U/type"),
            "expected `object`",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(
                    json!({"description": "u", "anyOf": [{"type": "string"}, {"$ref": "#/components/schemas/T"}]}),
                ),
            )],
            format!("{S}/U/anyOf/1"),
            "a named member after an unnamed one",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(json!({"description": "u", "anyOf": [{"type": "string", "minLength": 1}]})),
            )],
            format!("{S}/U/anyOf/0"),
            "an unnamed member with constraints or values",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(
                    json!({"description": "u", "oneOf": [{"$ref": "#/components/schemas/T"}], "discriminator": {"propertyName": "a"}}),
                ),
            )],
            format!("{S}/U/discriminator"),
            "missing `mapping`",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(
                    json!({"description": "u", "oneOf": [{"$ref": "#/components/schemas/T"}], "discriminator": {"propertyName": "a", "mapping": {"x": "#/components/schemas/Bad"}}}),
                ),
            )],
            format!("{S}/U/discriminator/mapping/x"),
            "`Bad` is not a member",
        ),
        (
            vec![
                (
                    format!("{S}/U"),
                    Some(
                        json!({"description": "u", "anyOf": [{"$ref": "#/components/schemas/A"}]}),
                    ),
                ),
                (
                    format!("{S}/A"),
                    Some(json!({"anyOf": [{"type": "string"}]})),
                ),
            ],
            format!("{S}/A"),
            "referenced as a type, but it is a request body, an error envelope or an alias",
        ),
        (
            vec![
                (t("/$ref"), Some(json!("#/components/schemas/MParams"))),
                (t("/type"), None),
            ],
            format!("{S}/MParams"),
            "referenced as a type, but it is a request body, an error envelope or an alias",
        ),
        // values
        (vec![(t(""), Some(json!(1)))], t(""), "expected an object"),
        (
            vec![(t("/$ref"), Some(json!("#/components/schemas/T")))],
            t(""),
            "`$ref` with `type`",
        ),
        (
            vec![(t(""), Some(json!({"$ref": 1})))],
            t("/$ref"),
            "expected a string",
        ),
        (
            vec![
                (t(""), Some(json!({"$ref": "#/components/schemas/A"}))),
                (
                    format!("{S}/A"),
                    Some(json!({"anyOf": [{"$ref": "#/components/schemas/B"}]})),
                ),
                (
                    format!("{S}/B"),
                    Some(json!({"anyOf": [{"$ref": "#/components/schemas/A"}]})),
                ),
            ],
            format!("{S}/B/anyOf/0"),
            "alias cycle through `A`",
        ),
        (
            vec![(t(""), Some(json!({"anyOf": [], "oneOf": []})))],
            t(""),
            "both `oneOf` and `anyOf`",
        ),
        (
            vec![(
                t(""),
                Some(json!({"anyOf": [{"type": "string", "enum": ["x"]}]})),
            )],
            t("/anyOf/0"),
            "`enum`, `const` or `default` in a union member",
        ),
        (
            vec![(
                t(""),
                Some(
                    json!({"anyOf": [{"type": "string", "minLength": 1}, {"type": "string", "minLength": 2}]}),
                ),
            )],
            t("/anyOf/0"),
            "constraints on one of several `string` members",
        ),
        (
            vec![
                (t(""), Some(json!({"$ref": "#/components/schemas/A"}))),
                (
                    format!("{S}/A"),
                    Some(
                        json!({"anyOf": [{"$ref": "#/components/schemas/B"}, {"type": "boolean"}]}),
                    ),
                ),
                (
                    format!("{S}/B"),
                    Some(
                        json!({"anyOf": [{"type": "integer"}, {"type": "string", "minLength": 1}]}),
                    ),
                ),
            ],
            format!("{S}/A/anyOf/0"),
            "constraints on a member they cannot apply to",
        ),
        (
            vec![(
                t(""),
                Some(json!({"anyOf": [{"type": "string"}], "items": {}})),
            )],
            t(""),
            "a union with `items`",
        ),
        (
            vec![(
                t(""),
                Some(json!({"anyOf": [{"type": "string"}], "type": "string"})),
            )],
            t("/type"),
            "a union with a primitive `type`",
        ),
        (
            vec![(t(""), Some(json!({"description": "d"})))],
            t(""),
            "a schema without `type`, `$ref` or `anyOf`",
        ),
        (
            vec![(t("/type"), Some(json!("file")))],
            t("/type"),
            "unknown type `file`",
        ),
        (
            vec![
                (t("/contentSchema"), Some(json!({"type": "file"}))),
                (t("/contentMediaType"), Some(json!("application/json"))),
            ],
            t("/contentSchema/type"),
            "unknown type `file`",
        ),
        (
            vec![(t("/format"), Some(json!("date")))],
            t("/format"),
            "`date` on `string`",
        ),
        (
            vec![(t("/type"), Some(json!("object")))],
            t(""),
            "an inline object schema",
        ),
        (
            vec![(t("/contentMediaType"), Some(json!("text/plain")))],
            t(""),
            "`contentMediaType` without `contentSchema`",
        ),
        (
            vec![(t("/contentSchema"), Some(json!({"type": "string"})))],
            t(""),
            "`contentSchema` needs `contentMediaType: application/json`",
        ),
        (
            vec![
                (t("/contentSchema"), Some(json!({"type": "string"}))),
                (t("/contentMediaType"), Some(json!("application/json"))),
                (t("/maxLength"), Some(json!(1))),
            ],
            t(""),
            "`contentSchema` with `maxLength`",
        ),
        (
            vec![(t("/minLength"), Some(json!("x")))],
            t("/minLength"),
            "a value of the wrong kind",
        ),
        (
            vec![(t("/minimum"), Some(json!("x")))],
            t("/minimum"),
            "a value of the wrong kind",
        ),
        (
            vec![(t("/pattern"), Some(json!(1)))],
            t("/pattern"),
            "a value of the wrong kind",
        ),
        (
            vec![(t("/enum"), Some(json!("x")))],
            t("/enum"),
            "expected an array",
        ),
        (
            vec![(t("/discriminator"), Some(json!({})))],
            t("/discriminator"),
            "unsupported `discriminator` here",
        ),
        (
            vec![(t("/type"), Some(json!("array")))],
            t(""),
            "missing `items`",
        ),
        // multipart bodies
        (
            vec![(
                format!("{OP}/requestBody/content"),
                Some(json!({"multipart/form-data": {"schema": {"allOf": []}}})),
            )],
            format!("{OP}/requestBody/content/multipart~1form-data/schema/allOf"),
            "expected one `$ref`",
        ),
        (
            vec![(
                format!("{OP}/requestBody/content"),
                Some(
                    json!({"multipart/form-data": {"schema": {"allOf": [{"$ref": "#/components/schemas/MParams"}], "unevaluatedProperties": {"type": "string"}}}}),
                ),
            )],
            format!(
                "{OP}/requestBody/content/multipart~1form-data/schema/unevaluatedProperties/type"
            ),
            "unsupported `type` here",
        ),
        (
            vec![(
                format!("{OP}/requestBody/content"),
                Some(
                    json!({"multipart/form-data": {"schema": {"allOf": [{"$ref": "#/components/schemas/MParams"}]}, "encoding": {"q": {"contentType": "application/json"}}}}),
                ),
            )],
            format!("{OP}/requestBody/content/multipart~1form-data/encoding/q"),
            "not a param of the body",
        ),
        (
            vec![(
                format!("{OP}/requestBody/content"),
                Some(
                    json!({"multipart/form-data": {"schema": {"allOf": [{"$ref": "#/components/schemas/MParams"}]}, "encoding": {"p": {}}}}),
                ),
            )],
            format!("{OP}/requestBody/content/multipart~1form-data/encoding/p"),
            "missing `contentType`",
        ),
        // code review findings
        (
            vec![(t(""), Some(json!({"anyOf": []})))],
            t("/anyOf"),
            "an empty union",
        ),
        (
            vec![(
                format!("{S}/Bad/properties/x"),
                Some(json!({"$ref": "#/components/schemas/Missing"})),
            )],
            format!("{S}/Bad"),
            "unresolved `$ref` `#/components/schemas/Missing`",
        ),
        (
            vec![(
                format!("{S}/Bad/properties/x"),
                Some(json!({"$ref": "#/components/schemas/T/properties/a"})),
            )],
            format!("{S}/Bad"),
            "`$ref` `#/components/schemas/T/properties/a` is not a schema",
        ),
        (
            vec![(
                format!("{S}/MParams/properties/j"),
                Some(
                    json!({"type": "string", "contentMediaType": "application/json", "contentEncoding": "base64",
                    "contentSchema": {"type": "string"}}),
                ),
            )],
            format!("{S}/MParams/properties/j"),
            "`contentSchema` with `contentEncoding`",
        ),
        (
            vec![(
                "/paths/~1m/parameters".into(),
                Some(json!([{"name": "x", "in": "query"}])),
            )],
            "/paths/~1m/parameters".into(),
            "unsupported `parameters` here",
        ),
        (
            vec![(format!("{OP}/parameters"), Some(json!([])))],
            format!("{OP}/parameters"),
            "unsupported `parameters` here",
        ),
        (
            vec![
                (t("/type"), Some(json!("integer"))),
                (t("/contentSchema"), Some(json!({"type": "string"}))),
            ],
            t(""),
            "`contentSchema` on `integer`",
        ),
        (
            vec![
                (t("/type"), Some(json!("array"))),
                (t("/items"), Some(json!({"type": "string"}))),
                (t("/contentMediaType"), Some(json!("application/json"))),
            ],
            t(""),
            "`contentMediaType` without `contentSchema`",
        ),
        (
            vec![(t("/anyOf"), Some(json!([])))],
            t("/type"),
            "a union with a primitive `type`",
        ),
        (
            vec![(format!("{S}/T/allOf"), Some(json!([{}])))],
            format!("{S}/T/allOf/0"),
            "unsupported `allOf` shape",
        ),
        (
            vec![(
                t(""),
                Some(json!({"$ref": "#/components/schemas/T/properties/a"})),
            )],
            t(""),
            "`$ref` `#/components/schemas/T/properties/a` is not a schema",
        ),
        (
            vec![(
                format!("{S}/Bad/properties/x"),
                Some(json!({"$ref": "#/components/schemas/MParams"})),
            )],
            format!("{S}/MParams"),
            "referenced as a type, but it is a request body, an error envelope or an alias",
        ),
        (
            vec![(
                format!("{S}/U"),
                Some(
                    json!({"description": "u", "oneOf": [{"$ref": "#/components/schemas/T"}],
                    "discriminator": {"propertyName": "a", "mapping": {"x": "#/components/schemas/T"}}}),
                ),
            )],
            format!("{S}/U/discriminator/mapping/x"),
            "`T.a` is not `const: \"x\"`",
        ),
    ];
    for (patches, at, message) in cases {
        let patches: Vec<(&str, Option<Value>)> = patches
            .iter()
            .map(|(p, v)| (p.as_str(), v.clone()))
            .collect();
        assert_eq!(
            error(&patched(&patches)),
            (at, message.to_owned()),
            "{patches:?}"
        );
    }
}

/// Each member's constraints move to the field when it is the only member of its JSON type (codex review: two
/// string members would merge into a narrower field); any JSON value is kept as a default.
#[test]
fn openapi_union_constraints_move_and_defaults_keep_json() {
    let a = format!("{S}/T/properties/a");
    let doc = patched(&[(
        &a,
        Some(json!({
            "anyOf": [
                {"type": "string", "minLength": 1, "maxLength": 2},
                {"type": "integer", "minimum": -5},
                {"type": "array", "items": {"type": "string"}, "maxItems": 3},
                {"type": "boolean"}
            ],
            "default": [null, -1, 1.5, {"k": "v"}]
        })),
    )]);
    let ir = run(&doc).unwrap().ir;
    let f = &ir.types[0].fields[0];
    let constraints: Vec<&Constraint> = f.constraints.iter().map(|c| &c.value).collect();
    assert_eq!(
        constraints,
        [
            &Constraint::MinLength(1),
            &Constraint::MaxLength(2),
            &Constraint::Minimum((-5).into()),
            &Constraint::MaxItems(3)
        ]
    );
    let default = &f.response.as_ref().unwrap().default.as_ref().unwrap().value;
    assert_eq!(*default, json!([null, -1, 1.5, {"k": "v"}]));
}

/// Code review findings: roots through error envelopes (aliases expanded) and through multipart file parts, a
/// media type `$ref` on an error response, an escaped schema name, and the dropped-fact keys of a JSON part.
#[test]
fn openapi_roots_refs_and_json_parts() {
    let doc = patched(&[
        (
            &format!("{S}/A~1B"),
            Some(json!({"type": "object", "description": "escaped"})),
        ),
        (
            &format!("{S}/Parts"),
            Some(json!({"type": "object", "description": "file parts"})),
        ),
        (
            &format!("{S}/Alias"),
            Some(json!({"anyOf": [{"$ref": "#/components/schemas/Inner"}, {"type": "string"}]})),
        ),
        (
            &format!("{S}/Inner"),
            Some(json!({"type": "object", "description": "via an alias"})),
        ),
        (
            &format!("{S}/Bad/properties/x"),
            Some(json!({"$ref": "#/components/schemas/Alias"})),
        ),
        (
            &format!("{S}/Bad/properties/y"),
            Some(json!({"$ref": "#/components/schemas/Alias"})),
        ),
        (
            &format!("{S}/T/properties/e"),
            Some(json!({"$ref": "#/components/schemas/A~1B"})),
        ),
        (
            &format!("{S}/MParams/properties/j"),
            Some(
                json!({"type": "string", "contentMediaType": "application/json", "deprecated": true,
                "contentSchema": {"type": "array", "items": {"type": "string"}}}),
            ),
        ),
        (
            &format!("{OP}/requestBody/content"),
            Some(json!({"multipart/form-data": {"schema": {
                "allOf": [{"$ref": "#/components/schemas/MParams"}],
                "unevaluatedProperties": {"$ref": "#/components/schemas/Parts"}
            }}})),
        ),
        (
            "/components/mediaTypes",
            Some(json!({"Bad": {"schema": {"$ref": "#/components/schemas/Bad"}}})),
        ),
        (
            "/components/responses/Bad/content/application~1json",
            Some(json!({"$ref": "#/components/mediaTypes/Bad"})),
        ),
    ]);
    let parsed = run(&doc).unwrap();
    let direction = |name: &str| ty(&parsed.ir, name).direction.value;
    assert_eq!(direction("Inner"), Direction::Response);
    assert_eq!(direction("Parts"), Direction::Request);
    assert_eq!(direction("A/B"), Direction::Both);
    let params = &parsed.ir.methods[0].params;
    let j = params.iter().find(|p| p.name == "j").unwrap();
    assert_eq!(
        j.ty.value,
        TypeRef::Array(Box::new(TypeRef::Prim(Prim::String)))
    );
    assert_eq!(parsed.warnings.len(), 1, "{:?}", parsed.warnings);
}

/// Multipart file parts given through an alias: the alias is expanded, its members are request types.
#[test]
fn openapi_multipart_parts_through_an_alias() {
    let doc = patched(&[
        (
            &format!("{S}/Files"),
            Some(json!({"anyOf": [{"$ref": "#/components/schemas/File"}, {"type": "string"}]})),
        ),
        (
            &format!("{S}/File"),
            Some(json!({"type": "object", "description": "a file"})),
        ),
        (
            &format!("{OP}/requestBody/content"),
            Some(json!({"multipart/form-data": {"schema": {
                "allOf": [{"$ref": "#/components/schemas/MParams"}],
                "unevaluatedProperties": {"$ref": "#/components/schemas/Files"}
            }}})),
        ),
    ]);
    let parsed = run(&doc).unwrap();
    assert_eq!(ty(&parsed.ir, "File").direction.value, Direction::Request);
}

/// A response component name with `/` and `~` goes through JSON pointer escaping both ways.
#[test]
fn openapi_pointer_escapes() {
    let doc = patched(&[
        (
            "/components/responses/Bad~1Request~0x",
            Some(
                json!({"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Bad"}}}}),
            ),
        ),
        (
            &format!("{OP}/responses/400"),
            Some(json!({"$ref": "#/components/responses/Bad~1Request~0x"})),
        ),
    ]);
    let ir = run(&doc).unwrap().ir;
    assert_eq!(ir.methods[0].errors["400"], "Bad/Request~x");
}

fn sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn pinned() -> PathBuf {
    // cargo runs tests in the package directory: a relative path is relative to the repository root
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    if let Some(path) = std::env::var_os("BUTCHER_OPENAPI") {
        return root.join(path);
    }
    let cache = root.join(DEFAULT_CACHE);
    let fetched = Fetched::load(&cache).unwrap_or_else(|e| {
        panic!("{e}: run `cargo xtask butcher fetch --openapi {PINNED_URL}` first, or set BUTCHER_OPENAPI")
    });
    cache.join(fetched.sources.openapi.unwrap().sha256.unwrap())
}

/// Live check of the counts on the pinned 10.4 schema: `cargo xtask butcher fetch --openapi <PINNED_URL>`, then
/// `BUTCHER_LIVE=1 cargo test -p butcher openapi_counts -- --ignored` (or set `BUTCHER_OPENAPI=<file>`).
#[test]
#[ignore = "needs a cached fetch of the pinned schema: BUTCHER_LIVE=1"]
fn openapi_counts() {
    if std::env::var_os("BUTCHER_LIVE").is_none() {
        return;
    }
    let path = pinned();
    let bytes = std::fs::read(&path).unwrap();
    assert_eq!(
        sha256(&bytes),
        PINNED_SHA256,
        "{}: not {PINNED_URL}",
        path.display()
    );
    let Parsed { ir, warnings } = parse(&path).unwrap();
    assert_eq!(ir.header.api_version, "10.4");
    let fields = || ir.types.iter().flat_map(|t| &t.fields);
    let params = || ir.methods.iter().flat_map(|m| &m.params);
    let names: Vec<&str> = ir
        .types
        .iter()
        .map(|t| t.name.as_str())
        .chain(ir.unions.iter().map(|u| u.name.as_str()))
        .collect();
    let constant = |u: &Option<Usage>| u.as_ref().is_some_and(|u| u.constant.is_some());
    let int64 = |t: &TypeRef| matches!(t, TypeRef::Prim(Prim::Int64));
    let counts = [
        ("types", ir.types.len()),
        ("unions", ir.unions.len()),
        ("methods", ir.methods.len()),
        (
            "discriminators",
            ir.unions
                .iter()
                .filter(|u| u.discriminator.is_some())
                .count(),
        ),
        (
            "undiscriminated unions",
            ir.unions
                .iter()
                .filter(|u| u.discriminator.is_none())
                .count(),
        ),
        (
            "consts",
            fields()
                .filter(|f| constant(&f.request) || constant(&f.response))
                .count()
                + params().filter(|p| p.constant.is_some()).count(),
        ),
        (
            "enums",
            fields().filter(|f| f.values.is_some()).count()
                + params().filter(|p| p.values.is_some()).count(),
        ),
        (
            "int64 fields and params",
            fields().filter(|f| int64(&f.ty.value)).count()
                + params().filter(|p| int64(&p.ty.value)).count(),
        ),
        (
            "multipart bodies",
            ir.methods
                .iter()
                .filter(|m| {
                    m.body
                        .as_ref()
                        .is_some_and(|b| b.media_type == "multipart/form-data")
                })
                .count(),
        ),
        (
            "Input* pairs",
            names
                .iter()
                .filter(|n| n.strip_prefix("Input").is_some_and(|x| names.contains(&x)))
                .count(),
        ),
    ];
    assert_eq!(
        counts,
        [
            ("types", 444),
            ("unions", 32),
            ("methods", 193),
            ("discriminators", 26),
            ("undiscriminated unions", 6),
            ("consts", 223),
            ("enums", 115),
            ("int64 fields and params", 177),
            ("multipart bodies", 33),
            // InputFile / File included
            ("Input* pairs", 75),
        ]
    );
    assert_eq!(warnings.len(), 7, "{warnings:#?}");
}

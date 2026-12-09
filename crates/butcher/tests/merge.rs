// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used)]

//! `merge.rs` and `butcher build` (C-08). The fixture pair in `fixtures/merge/` agrees: a twin
//! (`ChatPermissions` / `InputChatPermissions`), an inline variant (`Update.callback_query`), a union re-split
//! (`TransactionPartner`) and a type the schema models as a union (`SuggestedPostPrice`). Every test name holds
//! `merge`, so `cargo test -p butcher merge` runs them all.

use std::path::{Path, PathBuf};

use butcher::cli::{BuildArgs, Command, run};
use butcher::fetch::{Fetched, INDEX, sha256};
use butcher::ir::{Direction, Fact, Ir, Prim, Provenance, Source, TypeRef};
use butcher::manifest::{FetchStatus, Manifest, SourceRecord, Sources};
use butcher::merge::{
    self, Class, PIN_FILE, PREVIOUS_RULE, Pins, Previous, Report, Side, cross_check,
};
use serde_json::{Value, json};

fn fixture(name: &str) -> Ir {
    Ir::load(
        &Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("tests/fixtures/merge")
            .join(name),
    )
    .unwrap()
}

fn pair() -> (Ir, Ir) {
    (fixture("ir.html.json"), fixture("ir.openapi.json"))
}

fn pins(entries: &[(&str, Side)]) -> Pins {
    entries.iter().map(|(k, v)| ((*k).to_owned(), *v)).collect()
}

fn ty<'a>(ir: &'a Ir, name: &str) -> &'a butcher::ir::Type {
    ir.types.iter().find(|t| t.name == name).unwrap()
}

fn field<'a>(ir: &'a Ir, t: &str, f: &str) -> &'a butcher::ir::Field {
    ty(ir, t).fields.iter().find(|x| x.name == f).unwrap()
}

fn method<'a>(ir: &'a Ir, name: &str) -> &'a butcher::ir::Method {
    ir.methods.iter().find(|m| m.name == name).unwrap()
}

fn union<'a>(ir: &'a Ir, name: &str) -> &'a butcher::ir::Union {
    ir.unions.iter().find(|u| u.name == name).unwrap()
}

fn type_names(ir: &Ir) -> Vec<&str> {
    ir.types.iter().map(|t| t.name.as_str()).collect()
}

fn paths(report: &Report) -> Vec<(&str, Class)> {
    report
        .disagreements
        .iter()
        .map(|d| (d.path.as_str(), d.class))
        .collect()
}

fn pinned(path: &str) -> Provenance {
    Provenance::Overlay {
        file: PIN_FILE.to_owned(),
        key: format!("resolve.{path}"),
    }
}

fn heuristic(rule: &str) -> Provenance {
    Provenance::Heuristic(rule.to_owned())
}

fn errors_ir() -> Ir {
    Ir::load(&Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/ir.errors.json")).unwrap()
}

#[test]
fn merge_agreement() {
    let (html, oa) = pair();
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(paths(&report), []);
    assert!(!report.failed());

    let errors = errors_ir();
    let (ir, report) = merge::merge(&html, &oa, Some(&errors), &Pins::new()).unwrap();
    assert_eq!(report.dangling, Vec::<String>::new());
    assert_eq!(
        ir.header.sources,
        [Source::Html, Source::Openapi, Source::Errors]
    );
    assert!(!ir.header.html_only);
    assert_eq!(ir.header.api_date.as_deref(), Some("2026-11-09"));
    assert_eq!(ir.errors, errors.errors);
    // HTML skeleton first, then the schema-only entities a twin or a split explains, in schema order; the HTML
    // members of the re-split union and the type the schema models as a union are replaced
    assert_eq!(
        type_names(&ir),
        [
            "Update",
            "CallbackQuery",
            "ChatPermissions",
            "OriginUser",
            "BusinessCallbackQuery",
            "InputChatPermissions",
            "SuggestedPostPriceStar",
            "SuggestedPostPriceGram",
            "TypeUserSale",
            "TypeOther",
        ]
    );
    let unions: Vec<_> = ir.unions.iter().map(|u| u.name.as_str()).collect();
    assert_eq!(
        unions,
        ["TransactionPartner", "Origin", "SuggestedPostPrice"]
    );
    // facts from the schema, docs and sections from the HTML
    let update_id = field(&ir, "Update", "update_id");
    assert_eq!(update_id.ty, Fact::explicit(TypeRef::Prim(Prim::Int32)));
    assert_eq!(update_id.doc, "<p>Id</p>");
    assert_eq!(
        ty(&ir, "Update").section.as_deref(),
        Some("Getting updates")
    );
    assert_eq!(union(&ir, "SuggestedPostPrice").doc, "<p>A price.</p>");
    assert!(union(&ir, "SuggestedPostPrice").discriminator.is_some());
    assert_eq!(field(&ir, "Update", "partner").ty.by, Provenance::Explicit);
    let get_updates = method(&ir, "getUpdates");
    assert_eq!(get_updates.returns.by, Provenance::Explicit);
    assert_eq!(get_updates.params[0].constraints.len(), 1);
    assert_eq!(get_updates.errors.len(), 1);
    assert_eq!(get_updates.doc, "<p>Gets updates.</p>");
    // twins stay as the schema has them
    assert_eq!(
        ty(&ir, "ChatPermissions").direction.value,
        Direction::Response
    );
    assert_eq!(field(&ir, "ChatPermissions", "can_send").request, None);
    assert!(
        field(&ir, "InputChatPermissions", "can_send")
            .request
            .is_some()
    );
}

#[test]
fn merge_without_errors() {
    let (html, oa) = pair();
    let (ir, _) = merge::merge(&html, &oa, None, &Pins::new()).unwrap();
    assert_eq!(ir.header.sources, [Source::Html, Source::Openapi]);
    assert!(ir.errors.is_empty());
}

#[test]
fn merge_structural_disagreement_fails() {
    let (html, mut oa) = pair();
    oa.methods[0].params[0].required = Fact::explicit(true);
    let report = merge::merge(&html, &oa, None, &Pins::new()).unwrap_err();
    assert_eq!(
        paths(&report),
        [(
            "methods.getUpdates.params.offset.required",
            Class::Structural
        )]
    );
    let d = &report.disagreements[0];
    assert_eq!((d.rule.as_deref(), d.resolved), (None, None));
    assert_eq!(
        (d.html.clone(), d.openapi.clone()),
        (Some(json!(false)), Some(json!(true)))
    );
    assert!(report.failed());
}

#[test]
fn merge_structural_disagreement_resolved_by_pin() {
    let (html, mut oa) = pair();
    oa.methods[0].params[0].required = Fact::explicit(true);
    let path = "methods.getUpdates.params.offset.required";
    for (side, value) in [(Side::Openapi, true), (Side::Html, false)] {
        let (ir, report) = merge::merge(&html, &oa, None, &pins(&[(path, side)])).unwrap();
        assert_eq!(report.disagreements[0].resolved, Some(side));
        let required = &method(&ir, "getUpdates").params[0].required;
        assert_eq!(
            *required,
            Fact {
                value,
                by: pinned(path)
            }
        );
    }
}

#[test]
fn merge_heuristic_disagreement_fails_with_rule() {
    let (html, mut oa) = pair();
    oa.methods[0].returns = Fact::explicit(TypeRef::Ref("Update".to_owned()));
    let report = merge::merge(&html, &oa, None, &Pins::new()).unwrap_err();
    assert_eq!(
        paths(&report),
        [("methods.getUpdates.returns", Class::Heuristic)]
    );
    assert_eq!(report.disagreements[0].rule.as_deref(), Some("returns.r01"));
    let path = "methods.getUpdates.returns";
    let (ir, _) = merge::merge(&html, &oa, None, &pins(&[(path, Side::Html)])).unwrap();
    let returns = &method(&ir, "getUpdates").returns;
    let array = TypeRef::Array(Box::new(TypeRef::Ref("Update".to_owned())));
    assert_eq!(
        *returns,
        Fact {
            value: array,
            by: pinned(path)
        }
    );
}

#[test]
fn merge_doc_only_is_a_warning() {
    let (mut html, oa) = pair();
    html.types[0].doc.clear();
    let (ir, report) = merge::merge(&html, &oa, None, &Pins::new()).unwrap();
    assert_eq!(paths(&report), [("types.Update.doc", Class::Doc)]);
    let d = &report.disagreements[0];
    assert_eq!(
        (d.html.clone(), d.openapi.clone()),
        (None, Some(json!("An update.")))
    );
    assert_eq!(ty(&ir, "Update").doc, "");
    // a doc on both sides is never compared: HTML fragments and CommonMark always differ
    let (mut html, oa) = pair();
    html.types[0].doc = "<p>Something else</p>".to_owned();
    assert_eq!(paths(&cross_check(&html, &oa, &Pins::new())), []);
}

#[test]
fn merge_stale_pin_fails() {
    let (html, oa) = pair();
    let report = merge::merge(&html, &oa, None, &pins(&[("types.Nope", Side::Html)])).unwrap_err();
    assert_eq!(report.stale_pins, ["types.Nope"]);
    assert!(report.disagreements.is_empty());
}

#[test]
fn merge_int_width_and_union_order() {
    let (html, mut oa) = pair();
    // member order is structural
    let partner = oa
        .unions
        .iter_mut()
        .find(|u| u.name == "TransactionPartner")
        .unwrap();
    partner.members.value.reverse();
    let origin = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    origin.members.value.push("OriginUser".to_owned());
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(
        paths(&report),
        [],
        "a re-split union is compared without its replaced members"
    );
    // member order is structural: a named union and an inline one
    let (mut html, mut oa) = pair();
    let mut second = html.types[6].clone();
    second.name = "OriginChat".to_owned();
    html.types.push(second.clone());
    oa.types.push(second);
    let h = html.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    h.members.value.push("OriginChat".to_owned());
    let o = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    o.members.value.insert(0, "OriginChat".to_owned());
    let chat_id = TypeRef::Union(vec![
        TypeRef::Prim(Prim::String),
        TypeRef::Prim(Prim::Int64),
    ]);
    oa.methods[1].params[0].ty = Fact::explicit(chat_id);
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(
        paths(&report),
        [
            ("unions.Origin.members", Class::Structural),
            (
                "methods.setChatPermissions.params.chat_id.type",
                Class::Structural
            ),
        ]
    );
    // Bool vs True is structural
    let (html, mut oa) = pair();
    oa.types[3].fields[0].ty = Fact::explicit(TypeRef::Prim(Prim::True));
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(
        paths(&report),
        [(
            "types.ChatPermissions.fields.can_send.type",
            Class::Structural
        )]
    );
}

/// A variant whose fields are not a subset of the HTML type is not a split: it stays schema-only.
#[test]
fn merge_split_rules_are_strict() {
    let (html, mut oa) = pair();
    let business = oa
        .types
        .iter_mut()
        .find(|t| t.name == "BusinessCallbackQuery")
        .unwrap();
    business.fields[1].name = "chat_type".to_owned();
    let star = oa
        .types
        .iter_mut()
        .find(|t| t.name == "SuggestedPostPriceStar")
        .unwrap();
    star.fields[1].name = "stars".to_owned();
    let other = oa.types.iter_mut().find(|t| t.name == "TypeOther").unwrap();
    other.fields[0].name = "kind".to_owned();
    let report = cross_check(&html, &oa, &Pins::new());
    let found: Vec<_> = paths(&report).into_iter().map(|(p, _)| p).collect();
    assert_eq!(
        found,
        [
            "types.Update.fields.callback_query.type",
            "types.SuggestedPostPrice",
            "types.PartnerUser",
            "types.PartnerOther",
            "types.BusinessCallbackQuery",
            "types.SuggestedPostPriceStar",
            "types.SuggestedPostPriceGram",
            "types.TypeUserSale",
            "types.TypeOther",
            "unions.TransactionPartner.members",
        ]
    );
    let d = &report.disagreements[1];
    assert_eq!(
        (d.html.clone(), d.openapi.clone()),
        (Some(json!("type")), Some(json!("union")))
    );
}

/// A pair that disagrees on every kind of fact.
fn messy() -> (Ir, Ir) {
    let (mut html, mut oa) = pair();
    let s = |n: &str| n.to_owned();
    // entity presence both ways, kind both ways, an HTML-only and a schema-only method
    let mut extra = html.types[1].clone();
    extra.name = s("HtmlOnly");
    html.types.push(extra);
    let mut extra = oa.types[1].clone();
    extra.name = s("SchemaOnly");
    oa.types.push(extra);
    let mut kind = oa.types[1].clone();
    kind.name = s("Origin2");
    oa.types.push(kind);
    let mut kind = html.unions[1].clone();
    kind.name = s("Origin2");
    html.unions.push(kind);
    let mut kind = html.types[1].clone();
    kind.name = s("Kind");
    html.types.push(kind);
    let mut kind = oa.unions[2].clone();
    kind.name = s("Kind");
    oa.unions.push(kind);
    let mut lone = oa.unions[2].clone();
    lone.name = s("SchemaUnion");
    oa.unions.push(lone);
    let mut lone = html.unions[1].clone();
    lone.name = s("HtmlUnion");
    html.unions.push(lone);
    let mut m = html.methods[0].clone();
    m.name = s("htmlOnly");
    html.methods.push(m);
    let mut m = oa.methods[0].clone();
    m.name = s("schemaOnly");
    oa.methods.push(m);

    // fields and usages
    let cq = html
        .types
        .iter_mut()
        .find(|t| t.name == "CallbackQuery")
        .unwrap();
    cq.fields.remove(2); // inline_message_id: schema-only field
    let mut f = cq.fields[0].clone();
    f.name = s("html_field");
    cq.fields.push(f);
    cq.fields[1].request = cq.fields[1].response.clone(); // message: HTML-only request usage
    cq.fields[0].response.as_mut().unwrap().constant = Some(Fact::explicit(json!("x")));
    let update = oa.types.iter_mut().find(|t| t.name == "Update").unwrap();
    update.direction = Fact::explicit(Direction::Both);
    update.fields[0].response.as_mut().unwrap().constant = Some(Fact::explicit(json!(1)));
    let origin = oa
        .types
        .iter_mut()
        .find(|t| t.name == "OriginUser")
        .unwrap();
    origin.fields[0].response.as_mut().unwrap().constant = Some(Fact::explicit(json!("bot")));
    origin.fields[0].request = origin.fields[0].response.clone(); // schema-only request usage

    // twin: request type, request usage both ways, a twin-only field, an X-only field
    let input = oa
        .types
        .iter_mut()
        .find(|t| t.name == "InputChatPermissions")
        .unwrap();
    input.fields[0].ty = Fact::explicit(TypeRef::Prim(Prim::String));
    let mut only_input = input.fields[0].clone();
    only_input.name = s("input_only");
    input.fields.push(only_input);
    let perms = html
        .types
        .iter_mut()
        .find(|t| t.name == "ChatPermissions")
        .unwrap();
    let mut both = perms.fields[0].clone();
    both.name = s("input_only");
    both.response = None;
    both.request = None;
    both.response = Some(perms.fields[0].response.clone().unwrap());
    perms.fields.push(both);
    let mut resp_only = perms.fields[0].clone();
    resp_only.name = s("resp_only");
    perms.fields.push(resp_only);
    let oa_perms = oa
        .types
        .iter_mut()
        .find(|t| t.name == "ChatPermissions")
        .unwrap();
    let mut x_only = oa_perms.fields[0].clone();
    x_only.name = s("resp_only");
    oa_perms.fields.push(x_only);
    let mut dropped = oa_perms.fields[0].clone();
    dropped.name = s("x_extra");
    oa_perms.fields.push(dropped);

    // unions: members, other, twin union members
    let origin = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    origin.members.value.insert(0, s("CallbackQuery"));
    origin.other.push(TypeRef::Prim(Prim::String));
    let mut input_origin = origin.clone();
    input_origin.name = s("InputOrigin");
    input_origin.members.value = vec![s("InputChatPermissions")];
    input_origin.other.clear();
    oa.unions.push(input_origin);

    // params: presence both ways, type, constant
    let get = html
        .methods
        .iter_mut()
        .find(|m| m.name == "getUpdates")
        .unwrap();
    let mut p = get.params[0].clone();
    p.name = s("html_param");
    get.params.push(p);
    get.params[0].constant = Some(Fact::explicit(json!(0)));
    let set = oa
        .methods
        .iter_mut()
        .find(|m| m.name == "setChatPermissions")
        .unwrap();
    let mut p = set.params[0].clone();
    p.name = s("schema_param");
    set.params.push(p);
    set.params[0].ty = Fact::explicit(TypeRef::Prim(Prim::Int64));
    (html, oa)
}

fn pin_all(report: &Report, side: Side) -> Pins {
    let open = report
        .disagreements
        .iter()
        .filter(|d| d.class != Class::Doc);
    open.map(|d| (d.path.clone(), side)).collect()
}

/// Every disagreement `cross_check` reports can be pinned either way, and the merged IR then has no dangling
/// reference.
#[test]
fn merge_every_disagreement_pins_both_ways() {
    let (html, oa) = messy();
    let report = cross_check(&html, &oa, &Pins::new());
    let found: Vec<_> = paths(&report).into_iter().map(|(p, _)| p).collect();
    assert_eq!(
        found,
        [
            "types.Update.direction",
            "types.Update.fields.update_id.response.constant",
            "types.CallbackQuery.fields.id.response.constant",
            "types.CallbackQuery.fields.message.request",
            "types.CallbackQuery.fields.html_field",
            "types.CallbackQuery.fields.inline_message_id",
            "types.ChatPermissions.fields.can_send.request.type",
            "types.ChatPermissions.fields.input_only.request",
            "types.ChatPermissions.fields.input_only.response",
            "types.ChatPermissions.fields.resp_only.request",
            "types.ChatPermissions.fields.x_extra",
            "types.OriginUser.fields.type.request",
            "types.OriginUser.fields.type.response.constant",
            "types.HtmlOnly",
            "types.Kind",
            "types.SchemaOnly",
            "unions.Origin.members",
            "unions.Origin.other",
            "unions.Origin.request.members",
            "unions.Origin2",
            "unions.HtmlUnion",
            "unions.SchemaUnion",
            "methods.getUpdates.params.offset.constant",
            "methods.getUpdates.params.html_param",
            "methods.setChatPermissions.params.chat_id.type",
            "methods.setChatPermissions.params.schema_param",
            "methods.htmlOnly",
            "methods.schemaOnly",
        ]
    );
    assert!(
        cross_check(&html, &oa, &pin_all(&report, Side::Html))
            .stale_pins
            .is_empty()
    );

    let (ir, done) = merge::merge(&html, &oa, None, &pin_all(&report, Side::Openapi)).unwrap();
    assert!(
        done.disagreements
            .iter()
            .all(|d| d.resolved == Some(Side::Openapi))
    );
    let names = type_names(&ir);
    assert!(names.contains(&"SchemaOnly") && names.contains(&"Origin2"));
    assert!(!names.contains(&"HtmlOnly") && !names.contains(&"Kind"));
    assert!(
        ir.unions
            .iter()
            .any(|u| u.name == "Kind" || u.name == "SchemaUnion")
    );
    assert!(ir.methods.iter().any(|m| m.name == "schemaOnly"));
    assert!(!ir.methods.iter().any(|m| m.name == "htmlOnly"));
    let cq: Vec<_> = ty(&ir, "CallbackQuery")
        .fields
        .iter()
        .map(|f| f.name.as_str())
        .collect();
    assert_eq!(cq, ["id", "message", "inline_message_id"]);
    let path = "unions.Origin.members";
    assert_eq!(union(&ir, "Origin").members.by, pinned(path));
    assert_eq!(
        union(&ir, "InputOrigin").members.value,
        ["InputChatPermissions"]
    );
    let constant = &field(&ir, "Update", "update_id")
        .response
        .as_ref()
        .unwrap()
        .constant;
    let path = "types.Update.fields.update_id.response.constant";
    assert_eq!(
        *constant,
        Some(Fact {
            value: json!(1),
            by: pinned(path)
        })
    );

    let (ir, _) = merge::merge(&html, &oa, None, &pin_all(&report, Side::Html)).unwrap();
    let names = type_names(&ir);
    assert!(names.contains(&"HtmlOnly") && names.contains(&"Kind"));
    assert!(!names.contains(&"SchemaOnly") && !names.contains(&"Origin2"));
    assert!(
        ir.unions
            .iter()
            .any(|u| u.name == "Origin2" || u.name == "HtmlUnion")
    );
    assert!(
        !ir.unions
            .iter()
            .any(|u| u.name == "Kind" || u.name == "SchemaUnion")
    );
    assert!(ir.methods.iter().any(|m| m.name == "htmlOnly"));
    let cq: Vec<_> = ty(&ir, "CallbackQuery")
        .fields
        .iter()
        .map(|f| f.name.as_str())
        .collect();
    assert_eq!(cq, ["id", "message", "html_field"]);
    assert!(field(&ir, "CallbackQuery", "message").request.is_some());
    assert_eq!(field(&ir, "OriginUser", "type").request, None);
    assert_eq!(union(&ir, "Origin").other, []);
    assert_eq!(union(&ir, "InputOrigin").members.value, ["OriginUser"]);
    let input: Vec<_> = ty(&ir, "InputChatPermissions")
        .fields
        .iter()
        .map(|f| f.name.as_str())
        .collect();
    assert_eq!(input, ["can_send", "resp_only"]);
    let perms: Vec<_> = ty(&ir, "ChatPermissions")
        .fields
        .iter()
        .map(|f| f.name.as_str())
        .collect();
    assert_eq!(perms, ["can_send", "input_only", "resp_only"]);
    let can_send = field(&ir, "InputChatPermissions", "can_send");
    assert_eq!(can_send.ty.value, TypeRef::Prim(Prim::Bool));
    let set = method(&ir, "setChatPermissions");
    let params: Vec<_> = set.params.iter().map(|p| p.name.as_str()).collect();
    assert_eq!(params, ["chat_id", "permissions"]);
    let get = method(&ir, "getUpdates");
    assert_eq!(
        get.params[1].ty.by,
        pinned("methods.getUpdates.params.html_param")
    );
    assert_eq!(get.params[0].constant.as_ref().unwrap().value, json!(0));
}

/// A twin union that agrees, and a twin union of an HTML type: both kept as the schema has them.
#[test]
fn merge_twin_unions() {
    let (html, mut oa) = pair();
    let mut input = oa.unions[2].clone();
    input.name = "InputOrigin".to_owned();
    oa.unions.push(input);
    let mut input = oa.unions[2].clone();
    input.name = "InputCallbackQuery".to_owned();
    input.members.value = vec!["CallbackQuery".to_owned()];
    oa.unions.push(input);
    let (ir, report) = merge::merge(&html, &oa, None, &Pins::new()).unwrap();
    assert_eq!(paths(&report), []);
    assert_eq!(union(&ir, "InputOrigin").members, oa.unions[3].members);
    assert_eq!(
        union(&ir, "InputCallbackQuery").members.value,
        ["CallbackQuery"]
    );
}

#[test]
fn merge_dangling_reference_fails() {
    let (html, mut oa) = pair();
    oa.types[0].fields[0].ty = Fact::explicit(TypeRef::Ref("Missing".to_owned()));
    let path = "types.Update.fields.update_id.type";
    let report = merge::merge(&html, &oa, None, &pins(&[(path, Side::Openapi)])).unwrap_err();
    assert_eq!(report.dangling, ["types.Update.fields.update_id: Missing"]);
    let json: Value = serde_json::from_str(&report.to_json().unwrap()).unwrap();
    assert_eq!(
        json["dangling"][0],
        "types.Update.fields.update_id: Missing"
    );
}

#[test]
fn merge_twins() {
    let (html, oa) = pair();
    let twins = merge::twins(&oa, &html);
    assert_eq!(
        twins.into_iter().collect::<Vec<_>>(),
        [(
            "InputChatPermissions".to_owned(),
            "ChatPermissions".to_owned()
        )]
    );
}

#[test]
fn merge_unchanged_is_transitive() {
    let (mut html, _) = pair();
    // an enum is a node of the closure too (no adapter emits one yet)
    let kind: butcher::ir::Enum = serde_json::from_value(
        json!({"name": "Kind", "doc": "<p>A kind.</p>", "values": {"value": ["a"]}}),
    )
    .unwrap();
    html.enums.push(kind);
    html.types[6].fields[0].ty = Fact::explicit(TypeRef::Ref("Kind".to_owned()));
    let all = merge::unchanged(&html, &html);
    assert!(all.contains("enums.Kind"));
    assert!(all.contains("types.Update") && all.contains("unions.Origin"));
    assert!(all.contains("methods.getUpdates"));
    // docs and sections do not count
    let mut docs = html.clone();
    docs.types[6].doc = "<p>new</p>".to_owned();
    docs.types[6].section = Some("Elsewhere".to_owned());
    docs.types[6].fields[0].doc = "<p>new</p>".to_owned();
    docs.methods[0].params[0].doc = "<p>new</p>".to_owned();
    assert_eq!(merge::unchanged(&docs, &html), all);
    // a change in OriginUser changes everything that reaches it: the union, Update, getUpdates
    let mut changed = html.clone();
    changed.enums[0].values = Fact::explicit(vec![json!("b")]);
    let same = merge::unchanged(&changed, &html);
    let gone: Vec<_> = all.difference(&same).map(String::as_str).collect();
    assert_eq!(
        gone,
        [
            "enums.Kind",
            "methods.getUpdates",
            "types.OriginUser",
            "types.Update",
            "unions.Origin"
        ]
    );
}

fn previous() -> Previous {
    let (html, oa) = pair();
    let (merged, _) = merge::merge(&html, &oa, Some(&errors_ir()), &Pins::new()).unwrap();
    Previous {
        html,
        openapi: Some(oa),
        merged,
    }
}

/// 10.5 on top of the 10.4 snapshot: `Update` changes, a new type arrives, the rest is unchanged.
fn next_html() -> Ir {
    let (mut html, _) = pair();
    html.header.api_version = "10.5".to_owned();
    html.header.api_date = Some("2026-11-22".to_owned());
    let mut new = html.types[1].clone();
    new.name = "NewThing".to_owned();
    new.fields[1].ty.by = heuristic("type.ref");
    html.types.push(new);
    html.types[0].fields[3].response.as_mut().unwrap().required = Fact::explicit(true);
    html.types[2].doc = "<p>Rights, reworded.</p>".to_owned();
    html
}

#[test]
fn merge_html_only_fills_unchanged_entities() {
    let html = next_html();
    let prev = previous();
    let (ir, report) = merge::html_only(&html, None, Some(&prev), &Pins::new()).unwrap();
    assert!(ir.header.html_only);
    assert_eq!(ir.header.sources, [Source::Html]);
    assert_eq!(ir.header.api_version, "10.5");
    assert_eq!(report.previous.as_deref(), Some("10.4"));
    assert!(report.html_only);
    assert!(report.disagreements.is_empty() && report.dangling.is_empty());
    // the new entity keeps its HTML facts and rule ids
    let new = ty(&ir, "NewThing");
    assert_eq!(new.fields[1].ty.by, heuristic("type.ref"));
    // the changed one keeps the HTML facts
    assert_eq!(
        field(&ir, "Update", "update_id").ty,
        Fact::explicit(TypeRef::Prim(Prim::Int))
    );
    // an unchanged one comes from the previous merged IR with the current docs; a fact that differs is relabelled
    let perms = ty(&ir, "ChatPermissions");
    assert_eq!(perms.doc, "<p>Rights, reworded.</p>");
    assert_eq!(
        perms.direction,
        Fact {
            value: Direction::Response,
            by: heuristic(PREVIOUS_RULE)
        }
    );
    assert_eq!(field(&ir, "ChatPermissions", "can_send").request, None);
    let get = method(&ir, "setChatPermissions");
    let chat_id = TypeRef::Union(vec![
        TypeRef::Prim(Prim::Int64),
        TypeRef::Prim(Prim::String),
    ]);
    assert_eq!(
        get.params[0].ty,
        Fact {
            value: chat_id,
            by: heuristic(PREVIOUS_RULE)
        }
    );
    // an equal explicit fact stays explicit
    assert_eq!(get.params[0].required, Fact::explicit(true));
    // a schema-only fact (a constraint) is relabelled
    let offset = &method(&ir, "getUpdates").params;
    assert!(
        offset[0].constraints.is_empty(),
        "getUpdates reaches Update, which changed"
    );
    // what the unchanged entities need comes along, in the previous order
    let names = type_names(&ir);
    // `Update` changed and keeps its HTML refs; the unchanged `TransactionPartner` brings the schema's members;
    // `PartnerUser` / `PartnerOther` are unchanged but absent from the previous merged IR, so the HTML ones stay
    assert_eq!(
        names,
        [
            "Update",
            "CallbackQuery",
            "ChatPermissions",
            "SuggestedPostPrice",
            "PartnerUser",
            "PartnerOther",
            "OriginUser",
            "NewThing",
            "InputChatPermissions",
            "TypeUserSale",
            "TypeOther",
        ]
    );
    assert_eq!(
        union(&ir, "TransactionPartner").members.by,
        heuristic(PREVIOUS_RULE)
    );
    assert_eq!(
        ty(&ir, "InputChatPermissions").direction.by,
        heuristic(PREVIOUS_RULE)
    );
}

#[test]
fn merge_html_only_rebuild_is_a_fixpoint() {
    let html = next_html();
    // no previous snapshot, then itself
    let (first, report) = merge::html_only(&html, None, None, &Pins::new()).unwrap();
    assert_eq!(report.previous, None);
    assert_eq!(first.types, html.types);
    let own = Previous {
        html: html.clone(),
        openapi: None,
        merged: first.clone(),
    };
    let (again, _) = merge::html_only(&html, None, Some(&own), &Pins::new()).unwrap();
    assert_eq!(again, first);
    // an older merged snapshot, then itself
    let (first, _) = merge::html_only(&html, None, Some(&previous()), &Pins::new()).unwrap();
    let own = Previous {
        html: html.clone(),
        openapi: None,
        merged: first.clone(),
    };
    let (again, _) = merge::html_only(&html, None, Some(&own), &Pins::new()).unwrap();
    assert_eq!(again.to_json().unwrap(), first.to_json().unwrap());
}

#[test]
fn merge_html_only_requires_pins_for_previous_heuristics() {
    let html = next_html();
    let mut prev = previous();
    // the previous cross-check flagged a heuristic `getUpdates` return type
    prev.openapi.as_mut().unwrap().methods[0].returns =
        Fact::explicit(TypeRef::Ref("Update".to_owned()));
    let path = "methods.getUpdates.returns";
    let report = merge::html_only(&html, None, Some(&prev), &Pins::new()).unwrap_err();
    assert_eq!(paths(&report), [(path, Class::Heuristic)]);
    let ok = merge::html_only(&html, None, Some(&prev), &pins(&[(path, Side::Openapi)]));
    assert!(ok.is_ok());
    let stale = pins(&[(path, Side::Openapi), ("types.Nope", Side::Html)]);
    let report = merge::html_only(&html, None, Some(&prev), &stale).unwrap_err();
    assert_eq!(report.stale_pins, ["types.Nope"]);
    // an html-only previous snapshot ran no cross-check: nothing to re-check, no pin is judged stale
    prev.merged.header.html_only = true;
    let (_, report) = merge::html_only(&html, None, Some(&prev), &stale).unwrap();
    assert!(report.disagreements.is_empty() && report.stale_pins.is_empty());
}

#[test]
fn merge_html_only_dangling_fails() {
    let mut html = next_html();
    html.types[0].fields[0].ty = Fact::explicit(TypeRef::Ref("Missing".to_owned()));
    let report = merge::html_only(&html, Some(&errors_ir()), None, &Pins::new()).unwrap_err();
    assert_eq!(report.dangling, ["types.Update.fields.update_id: Missing"]);
}

// -------------------------------------------------------------------------------------------------------------
// `butcher build`

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("butcher-merge-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("overlay")).unwrap();
    // the C-03 page excerpt needs its one return-type pin (tests/html.rs)
    std::fs::write(dir.join("overlay/heuristics.toml"), RETURNS).unwrap();
    // C-09's resolve check: a keyword field and an undiscriminated decoded union
    std::fs::write(dir.join("overlay/names.toml"), NAMES).unwrap();
    std::fs::write(dir.join("overlay/unions.toml"), UNIONS).unwrap();
    dir
}

const NAMES: &str = "[types.Message]\nfrom = \"from_user\"\n";
const UNIONS: &str = r#"[MessageOrigin]
tag = "type"

[MaybeInaccessibleMessage]
rules = [{ member = "InaccessibleMessage", field = "date", eq = 0 }]

[RichText]
rules = [{ member = "RichTextBold", field = "type", present = true }]

["Message.dice"]
rules = [{ member = "StakeDice", field = "stake", present = true }]
"#;

const RETURNS: &str = "[returns]\ngetChatMenuButton = { ref = \"Widget\" }\n";

fn record(url: &str, bytes: Option<&[u8]>) -> SourceRecord {
    SourceRecord {
        url: url.to_owned(),
        status: if bytes.is_some() {
            FetchStatus::Ok
        } else {
            FetchStatus::Unreachable
        },
        http_status: bytes.map(|_| 200),
        fetched_at: "2026-12-07T00:00:00Z".parse().unwrap(),
        sha256: bytes.map(sha256),
    }
}

/// A cache with the C-03 page (10.5), the C-04 schema (10.4, unless `schema_version` rewrites it) and errors.json.
fn cache(dir: &Path, schema_version: Option<&str>, errors: bool) -> PathBuf {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures");
    let page = std::fs::read(root.join("html/page.html")).unwrap();
    let mut api = std::fs::read_to_string(root.join("openapi/api.json")).unwrap();
    if let Some(v) = schema_version {
        api = api.replace("\"version\": \"10.4\"", &format!("\"version\": \"{v}\""));
    }
    let errs = std::fs::read(root.join("errors.json")).unwrap();
    let cache = dir.join("cache");
    std::fs::create_dir_all(&cache).unwrap();
    for bytes in [page.as_slice(), api.as_bytes(), errs.as_slice()] {
        std::fs::write(cache.join(sha256(bytes)), bytes).unwrap();
    }
    let fetched = Fetched {
        butcher: "0.1.0".to_owned(),
        sources: Sources {
            html: record("https://core.telegram.org/bots/api", Some(&page)),
            preview: None,
            openapi: Some(record(
                "https://corefork.telegram.org/bots/api.json",
                Some(api.as_bytes()),
            )),
            errors: Some(record(
                "https://corefork.telegram.org/bots/errors.json",
                errors.then_some(errs.as_slice()),
            )),
        },
    };
    std::fs::write(cache.join(INDEX), fetched.to_toml().unwrap()).unwrap();
    cache
}

fn build(dir: &Path, cache: &Path, previous: Option<PathBuf>) -> Result<(), String> {
    run(Command::Build(BuildArgs {
        cache: cache.to_owned(),
        offline: None,
        overlay: dir.join("overlay"),
        snapshots: dir.join("snapshots"),
        previous,
        report: dir.join("out/report.json"),
        ledger: concat!(env!("CARGO_MANIFEST_DIR"), "/../../butcher/ledger.toml").into(),
    }))
}

fn read(path: &Path) -> String {
    std::fs::read_to_string(path).unwrap()
}

#[test]
fn merge_cli_build_fails_on_a_resolve_error() {
    let dir = scratch("resolve");
    std::fs::remove_file(dir.join("overlay/names.toml")).unwrap();
    let cache = cache(&dir, None, true);
    let e = build(&dir, &cache, None).unwrap_err();
    assert_eq!(
        e,
        "build: Message.from: `from` is not a Python identifier (or is a keyword); add a rename to names.toml"
    );
    assert!(
        !dir.join("snapshots/10.5").exists(),
        "a failed resolve writes no snapshot"
    );
    // a decoded undiscriminated union without a `unions.toml` rule fails the build (D107)
    let dir = scratch("resolve-union");
    std::fs::remove_file(dir.join("overlay/unions.toml")).unwrap();
    let e = build(&dir, &cache, None).unwrap_err();
    assert_eq!(
        e,
        "build: MessageOrigin: decoded union without a discriminator; add a `tag` or `rules` to unions.toml (D107)"
    );
}

#[test]
fn merge_cli_build_html_only_is_byte_identical() {
    let dir = scratch("identical");
    let cache = cache(&dir, None, true);
    build(&dir, &cache, None).unwrap();
    let snap = dir.join("snapshots/10.5");
    let first: Vec<String> = ["ir.json", "manifest.toml", "ir.html.json", "ir.errors.json"]
        .iter()
        .map(|n| read(&snap.join(n)))
        .collect();
    assert!(
        !snap.join("ir.openapi.json").exists(),
        "a lagging schema is not part of the snapshot"
    );
    let manifest = Manifest::load(&snap.join("manifest.toml")).unwrap();
    assert!(manifest.html_only && !manifest.errors_reused);
    assert!(manifest.overlay_sha256.is_some());
    let report: Value = serde_json::from_str(&read(&dir.join("out/report.json"))).unwrap();
    assert_eq!(report["html_only"], true);
    assert!(report.get("previous").is_none());
    // the second run reads the first as its previous snapshot
    build(&dir, &cache, None).unwrap();
    let again: Vec<String> = ["ir.json", "manifest.toml", "ir.html.json", "ir.errors.json"]
        .iter()
        .map(|n| read(&snap.join(n)))
        .collect();
    assert_eq!(again, first);
    let report: Value = serde_json::from_str(&read(&dir.join("out/report.json"))).unwrap();
    assert_eq!(report["previous"], "10.5");
}

#[test]
fn merge_cli_build_failure_writes_the_report() {
    let dir = scratch("fail");
    let cache = cache(&dir, Some("10.5"), true);
    let message = build(&dir, &cache, None).unwrap_err();
    assert!(
        message.starts_with("build: ") && message.contains("unresolved"),
        "{message}"
    );
    let report: Value = serde_json::from_str(&read(&dir.join("out/report.json"))).unwrap();
    assert_eq!(report["html_only"], false);
    assert!(!report["disagreements"].as_array().unwrap().is_empty());
    assert!(!dir.join("snapshots").exists());

    // pin everything to the schema: the equal-version build passes and writes the schema IR too
    let mut toml = format!("{RETURNS}[resolve]\n");
    for d in report["disagreements"].as_array().unwrap() {
        if d["class"] != "doc" {
            toml.push_str(&format!("{} = \"openapi\"\n", d["path"]));
        }
    }
    std::fs::write(dir.join("overlay/heuristics.toml"), toml).unwrap();
    build(&dir, &cache, None).unwrap();
    let snap = dir.join("snapshots/10.5");
    assert!(snap.join("ir.openapi.json").exists());
    let ir = Ir::load(&snap.join("ir.json")).unwrap();
    assert!(!ir.header.html_only);
    // the equal-version build is byte-identical on a second run too
    let files = [
        "ir.json",
        "manifest.toml",
        "ir.html.json",
        "ir.openapi.json",
        "ir.errors.json",
    ];
    let first: Vec<String> = files.iter().map(|n| read(&snap.join(n))).collect();
    build(&dir, &cache, None).unwrap();
    let again: Vec<String> = files.iter().map(|n| read(&snap.join(n))).collect();
    assert_eq!(again, first);
}

#[test]
fn merge_cli_build_reuses_errors_and_keeps_one_version() {
    let dir = scratch("reuse");
    // a 10.4 snapshot to build on, then 10.5 with errors.json unreachable
    std::fs::create_dir_all(dir.join("snapshots/10.4")).unwrap();
    let prev = previous();
    let old = dir.join("snapshots/10.4");
    prev.html.write(&old.join("ir.html.json")).unwrap();
    prev.merged.write(&old.join("ir.json")).unwrap();
    prev.openapi
        .as_ref()
        .unwrap()
        .write(&old.join("ir.openapi.json"))
        .unwrap();
    errors_ir().write(&old.join("ir.errors.json")).unwrap();
    std::fs::write(old.join("manifest.toml"), "").unwrap();
    // a directory without a manifest is no snapshot: never read, never deleted
    std::fs::create_dir_all(dir.join("snapshots/notes")).unwrap();
    let cache = cache(&dir, None, false);
    build(&dir, &cache, None).unwrap();
    assert!(!old.exists(), "the older version directory is deleted");
    assert!(dir.join("snapshots/notes").exists());
    let snap = dir.join("snapshots/10.5");
    let manifest = Manifest::load(&snap.join("manifest.toml")).unwrap();
    assert!(manifest.errors_reused);
    assert_eq!(
        read(&snap.join("ir.errors.json")),
        errors_ir().to_json().unwrap()
    );
    let ir = Ir::load(&snap.join("ir.json")).unwrap();
    assert_eq!(ir.header.sources, [Source::Html, Source::Errors]);

    // --previous names a snapshot elsewhere; a previous without ir.errors.json reuses nothing
    let elsewhere = dir.join("elsewhere");
    std::fs::create_dir_all(&elsewhere).unwrap();
    prev.html.write(&elsewhere.join("ir.html.json")).unwrap();
    prev.merged.write(&elsewhere.join("ir.json")).unwrap();
    prev.openapi
        .as_ref()
        .unwrap()
        .write(&elsewhere.join("ir.openapi.json"))
        .unwrap();
    build(&dir, &cache, Some(elsewhere)).unwrap();
    let manifest = Manifest::load(&snap.join("manifest.toml")).unwrap();
    assert!(!manifest.errors_reused);
    assert!(!snap.join("ir.errors.json").exists());
}

#[test]
fn merge_cli_build_errors() {
    let dir = scratch("errors");
    let cache = cache(&dir, None, true);
    for v in ["10.3", "10.4"] {
        std::fs::create_dir_all(dir.join("snapshots").join(v)).unwrap();
        std::fs::write(dir.join("snapshots").join(v).join("manifest.toml"), "").unwrap();
    }
    std::fs::create_dir_all(dir.join("snapshots/.git-keep")).unwrap();
    std::fs::write(dir.join("snapshots/README"), "").unwrap();
    let message = build(&dir, &cache, None).unwrap_err();
    assert!(message.contains("2 snapshot directories"), "{message}");
    // an unreachable page
    let mut fetched = Fetched::load(&cache).unwrap();
    fetched.sources.html = record("https://core.telegram.org/bots/api", None);
    std::fs::write(cache.join(INDEX), fetched.to_toml().unwrap()).unwrap();
    let message = build(&dir, &cache, Some(dir.join("none"))).unwrap_err();
    assert_eq!(message, "build: the HTML page is unreachable");
    // file-system errors: the snapshots path is a file; the report's directory is a file
    let file = dir.join("file");
    std::fs::write(&file, "").unwrap();
    let cache = self::cache(&dir.join("ok"), None, true);
    let args = |snapshots: &Path, report: PathBuf| BuildArgs {
        cache: cache.clone(),
        offline: None,
        overlay: dir.join("overlay"),
        snapshots: snapshots.to_owned(),
        previous: None,
        report,
        ledger: concat!(env!("CARGO_MANIFEST_DIR"), "/../../butcher/ledger.toml").into(),
    };
    let message = run(Command::Build(args(&file, dir.join("r.json")))).unwrap_err();
    assert!(message.contains("file"), "{message}");
    let message = run(Command::Build(args(&dir.join("s"), file.join("r.json")))).unwrap_err();
    assert!(message.contains("file"), "{message}");
}

#[test]
fn merge_cli_build_with_preview_and_no_schema() {
    let dir = scratch("preview");
    let cache = cache(&dir, None, false);
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures");
    let preview = std::fs::read(root.join("html/preview.html")).unwrap();
    std::fs::write(cache.join(sha256(&preview)), &preview).unwrap();
    let mut fetched = Fetched::load(&cache).unwrap();
    fetched.sources.preview = Some(record(
        "https://corefork.telegram.org/bots/api",
        Some(&preview),
    ));
    fetched.sources.openapi = Some(record("https://corefork.telegram.org/bots/api.json", None));
    std::fs::write(cache.join(INDEX), fetched.to_toml().unwrap()).unwrap();
    build(&dir, &cache, None).unwrap();
    let ir = Ir::load(&dir.join("snapshots/10.5/ir.json")).unwrap();
    assert!(ir.header.preview && ir.header.html_only);
    // errors.json unreachable and no previous snapshot: no errors at all
    assert_eq!(ir.header.sources, [Source::Html]);
}

// -------------------------------------------------------------------------------------------------------------
// review fixes (one test per finding)

/// A split whose variants keep the field names but change a field's type is no split.
#[test]
fn merge_split_needs_equal_field_types() {
    let (html, mut oa) = pair();
    let star = oa
        .types
        .iter_mut()
        .find(|t| t.name == "SuggestedPostPriceStar")
        .unwrap();
    star.fields[1].ty = Fact::explicit(TypeRef::Prim(Prim::String));
    let business = oa
        .types
        .iter_mut()
        .find(|t| t.name == "BusinessCallbackQuery")
        .unwrap();
    business.fields[1].ty = Fact::explicit(TypeRef::Prim(Prim::Int64));
    let report = cross_check(&html, &oa, &Pins::new());
    let found: Vec<_> = paths(&report).into_iter().map(|(p, _)| p).collect();
    assert_eq!(
        found,
        [
            "types.Update.fields.callback_query.type",
            "types.SuggestedPostPrice",
            "types.BusinessCallbackQuery",
            "types.SuggestedPostPriceStar",
            "types.SuggestedPostPriceGram",
        ]
    );
}

/// An inline variant stands for its HTML type only inside the union that holds both.
#[test]
fn merge_variant_alone_is_compared() {
    let (mut html, mut oa) = pair();
    let mut p = html.methods[0].params[0].clone();
    p.name = "query".to_owned();
    p.ty = Fact::explicit(TypeRef::Ref("CallbackQuery".to_owned()));
    html.methods[0].params.push(p.clone());
    p.ty = Fact::explicit(TypeRef::Ref("BusinessCallbackQuery".to_owned()));
    oa.methods[0].params.push(p);
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(
        paths(&report),
        [("methods.getUpdates.params.query.type", Class::Structural)]
    );
}

/// Pinning a re-split union's members to the HTML brings back the member types the split replaced.
#[test]
fn merge_split_union_pinned_html_keeps_its_members() {
    let (mut html, oa) = pair();
    let partner = html
        .unions
        .iter_mut()
        .find(|u| u.name == "TransactionPartner")
        .unwrap();
    partner.members.value.push("OriginUser".to_owned());
    let path = "unions.TransactionPartner.members";
    assert_eq!(
        paths(&cross_check(&html, &oa, &Pins::new())),
        [(path, Class::Structural)]
    );
    let (ir, report) = merge::merge(&html, &oa, None, &pins(&[(path, Side::Html)])).unwrap();
    assert!(report.dangling.is_empty());
    let names = type_names(&ir);
    assert!(names.contains(&"PartnerUser") && names.contains(&"PartnerOther"));
}

/// An `html` members pin also drops the discriminator entries of the members it removes.
#[test]
fn merge_members_pin_reconciles_the_discriminator() {
    let (html, mut oa) = pair();
    let mut chat = oa
        .types
        .iter()
        .find(|t| t.name == "OriginUser")
        .unwrap()
        .clone();
    chat.name = "OriginChat".to_owned();
    oa.types.push(chat);
    let origin = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    origin.members.value.push("OriginChat".to_owned());
    let disc = json!({"value": {"field": "type", "mapping": {"user": "OriginUser", "chat": "OriginChat"}}});
    origin.discriminator = Some(serde_json::from_value(disc).unwrap());
    let both = pins(&[
        ("unions.Origin.members", Side::Html),
        ("types.OriginChat", Side::Html),
    ]);
    let (ir, report) = merge::merge(&html, &oa, None, &both).unwrap();
    assert!(report.dangling.is_empty());
    let mapping = &union(&ir, "Origin")
        .discriminator
        .as_ref()
        .unwrap()
        .value
        .mapping;
    assert_eq!(mapping.keys().collect::<Vec<_>>(), ["user"]);
    // no member left in the mapping: no discriminator
    let origin = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    origin
        .discriminator
        .as_mut()
        .unwrap()
        .value
        .mapping
        .remove("user");
    let (ir, _) = merge::merge(&html, &oa, None, &both).unwrap();
    assert_eq!(union(&ir, "Origin").discriminator, None);
}

/// A changed pin reaches the facts an html-only build reuses: the previous snapshot is merged again.
#[test]
fn merge_html_only_applies_current_pins_to_reused_facts() {
    let mut html = next_html();
    let mut prev = previous();
    for ir in [&mut html, &mut prev.html] {
        ir.methods[1].returns.by = heuristic("returns.r10");
    }
    prev.openapi.as_mut().unwrap().methods[1].returns = Fact::explicit(TypeRef::Prim(Prim::Bool));
    let path = "methods.setChatPermissions.returns";
    for (side, value) in [(Side::Openapi, Prim::Bool), (Side::Html, Prim::True)] {
        let (ir, report) =
            merge::html_only(&html, None, Some(&prev), &pins(&[(path, side)])).unwrap();
        assert_eq!(paths(&report), [(path, Class::Heuristic)]);
        assert_eq!(
            method(&ir, "setChatPermissions").returns.value,
            TypeRef::Prim(value)
        );
    }
}

/// An HTML-only field of a twin type pinned `html` keeps its request side on `InputX`; a field a request pin adds
/// to `InputX` names that pin.
#[test]
fn merge_twin_field_pins() {
    let (mut html, oa) = pair();
    let perms = html
        .types
        .iter_mut()
        .find(|t| t.name == "ChatPermissions")
        .unwrap();
    let mut new = perms.fields[0].clone();
    new.name = "new_flag".to_owned();
    perms.fields.push(new.clone());
    new.name = "write_only".to_owned();
    new.response = None;
    perms.fields.push(new);
    let mut both = oa.clone();
    let x = both
        .types
        .iter_mut()
        .find(|t| t.name == "ChatPermissions")
        .unwrap();
    let mut read = x.fields[0].clone();
    read.name = "read".to_owned();
    x.fields.push(read);
    let perms = html
        .types
        .iter_mut()
        .find(|t| t.name == "ChatPermissions")
        .unwrap();
    let mut read = perms.fields[0].clone();
    read.name = "read".to_owned();
    perms.fields.push(read);
    let report = cross_check(&html, &both, &Pins::new());
    let found: Vec<_> = paths(&report).into_iter().map(|(p, _)| p).collect();
    assert_eq!(
        found,
        [
            "types.ChatPermissions.fields.new_flag",
            "types.ChatPermissions.fields.write_only",
            "types.ChatPermissions.fields.read.request",
        ]
    );
    let (ir, _) = merge::merge(&html, &both, None, &pin_all(&report, Side::Html)).unwrap();
    let x = field(&ir, "ChatPermissions", "new_flag");
    assert!(x.request.is_none() && x.response.is_some());
    let input = field(&ir, "InputChatPermissions", "new_flag");
    assert!(input.request.is_some() && input.response.is_none());
    assert!(
        !ty(&ir, "ChatPermissions")
            .fields
            .iter()
            .any(|f| f.name == "write_only")
    );
    assert!(
        field(&ir, "InputChatPermissions", "write_only")
            .request
            .is_some()
    );
    let added = field(&ir, "InputChatPermissions", "read");
    assert_eq!(
        added.ty.by,
        pinned("types.ChatPermissions.fields.read.request")
    );
}

#[test]
fn merge_twin_needs_its_type_in_the_schema() {
    let (html, mut oa) = pair();
    oa.types.retain(|t| t.name != "ChatPermissions");
    assert!(merge::twins(&oa, &html).is_empty());
}

#[test]
fn merge_doc_pin_is_stale() {
    let (mut html, oa) = pair();
    html.types[0].doc.clear();
    let report = merge::merge(
        &html,
        &oa,
        None,
        &pins(&[("types.Update.doc", Side::Openapi)]),
    )
    .unwrap_err();
    assert_eq!(report.stale_pins, ["types.Update.doc"]);
    assert_eq!(report.disagreements[0].resolved, None);
}

/// The gap fill carries a schema-only enum an unchanged entity references.
#[test]
fn merge_html_only_carries_enums() {
    let html = next_html();
    let mut prev = previous();
    prev.openapi = None;
    let kind: butcher::ir::Enum =
        serde_json::from_value(json!({"name": "Kind", "values": {"value": ["user"]}})).unwrap();
    prev.merged.enums.push(kind);
    let origin = prev
        .merged
        .types
        .iter_mut()
        .find(|t| t.name == "OriginUser")
        .unwrap();
    origin.fields[0].ty = Fact::explicit(TypeRef::Ref("Kind".to_owned()));
    let (ir, report) = merge::html_only(&html, None, Some(&prev), &Pins::new()).unwrap();
    assert!(report.dangling.is_empty());
    assert_eq!(ir.enums[0].values.by, heuristic(PREVIOUS_RULE));
}

#[test]
fn merge_cli_build_refuses_to_drop_a_merged_snapshot() {
    let dir = scratch("refuse");
    let cache = cache(&dir, Some("10.5"), true);
    build(&dir, &cache, None).unwrap_err();
    let report: Value = serde_json::from_str(&read(&dir.join("out/report.json"))).unwrap();
    let mut toml = format!("{RETURNS}[resolve]\n");
    for d in report["disagreements"].as_array().unwrap() {
        if d["class"] != "doc" {
            toml.push_str(&format!("{} = \"openapi\"\n", d["path"]));
        }
    }
    std::fs::write(dir.join("overlay/heuristics.toml"), toml).unwrap();
    // a half-written snapshot of another version: a merged build never reads it
    std::fs::create_dir_all(dir.join("snapshots/10.4")).unwrap();
    std::fs::write(dir.join("snapshots/10.4/manifest.toml"), "").unwrap();
    build(&dir, &cache, Some(dir.join("snapshots/10.4"))).unwrap();
    // now the schema fetch fails: the merged 10.5 snapshot is not rewritten as html-only
    let mut fetched = Fetched::load(&cache).unwrap();
    fetched.sources.openapi = Some(record("https://corefork.telegram.org/bots/api.json", None));
    std::fs::write(cache.join(INDEX), fetched.to_toml().unwrap()).unwrap();
    let message = build(&dir, &cache, None).unwrap_err();
    assert!(message.contains("no schema of 10.5"), "{message}");
    assert!(dir.join("snapshots/10.5/ir.openapi.json").exists());
}

// -------------------------------------------------------------------------------------------------------------
// scoped re-review fixes

/// A named schema union holding `X` and its inline variant `V` compares equal to the HTML union holding `X`.
#[test]
fn merge_variant_in_a_named_union() {
    let (html, mut oa) = pair();
    let mut cq = oa.unions[2].clone();
    cq.name = "Query".to_owned();
    cq.members.value = vec![
        "CallbackQuery".to_owned(),
        "BusinessCallbackQuery".to_owned(),
    ];
    oa.unions.push(cq.clone());
    let mut html = html;
    cq.members.value.truncate(1);
    html.unions.push(cq);
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(paths(&report), []);
}

/// One variant next to two different HTML types: each union folds it into the type it holds.
#[test]
fn merge_variant_of_two_types() {
    let (mut html, mut oa) = pair();
    // `Message2` in both IRs, with `CallbackQuery`'s fields
    for ir in [&mut html, &mut oa] {
        let mut t = ir
            .types
            .iter()
            .find(|t| t.name == "CallbackQuery")
            .unwrap()
            .clone();
        t.name = "Message2".to_owned();
        ir.types.push(t);
    }
    let mut p = html.methods[0].params[0].clone();
    p.name = "m".to_owned();
    p.ty = Fact::explicit(TypeRef::Ref("Message2".to_owned()));
    html.methods[0].params.push(p.clone());
    let union = |x: &str| {
        TypeRef::Union(vec![
            TypeRef::Ref(x.to_owned()),
            TypeRef::Ref("BusinessCallbackQuery".to_owned()),
        ])
    };
    p.ty = Fact::explicit(union("Message2"));
    oa.methods[0].params.push(p);
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(paths(&report), []);
}

/// A variant whose field names another variant still fits: variants are found to a fixpoint and a bare variant
/// ref equals its HTML type inside `fits`.
#[test]
fn merge_variant_fields_may_name_variants() {
    let (mut html, mut oa) = pair();
    // HTML `Holder { query: CallbackQuery }`; schema `Holder | BusinessHolder { query: BusinessCallbackQuery }`
    let mut holder = html.types[1].clone();
    holder.name = "Holder".to_owned();
    holder.fields.truncate(2);
    holder.fields[0].name = "query".to_owned();
    holder.fields[0].ty = Fact::explicit(TypeRef::Ref("CallbackQuery".to_owned()));
    holder.fields[1].name = "queries".to_owned();
    let array = |n: &str| TypeRef::Array(Box::new(TypeRef::Ref(n.to_owned())));
    holder.fields[1].ty = Fact::explicit(array("CallbackQuery"));
    html.types.push(holder.clone());
    oa.types.push(holder.clone());
    holder.name = "BusinessHolder".to_owned();
    holder.fields[0].ty = Fact::explicit(TypeRef::Ref("BusinessCallbackQuery".to_owned()));
    holder.fields[1].ty = Fact::explicit(array("BusinessCallbackQuery"));
    oa.types.push(holder);
    let mut f = html.types[0].fields[0].clone();
    f.name = "holder".to_owned();
    f.ty = Fact::explicit(TypeRef::Ref("Holder".to_owned()));
    html.types[0].fields.push(f.clone());
    // listed before the union that makes `BusinessCallbackQuery` a variant
    f.ty = Fact::explicit(TypeRef::Union(vec![
        TypeRef::Ref("Holder".to_owned()),
        TypeRef::Ref("BusinessHolder".to_owned()),
    ]));
    oa.types[0].fields.insert(0, f.clone());
    html.types[0].fields.retain(|x| x.name != "holder");
    html.types[0].fields.insert(0, f.clone());
    html.types[0].fields[0].ty = Fact::explicit(TypeRef::Ref("Holder".to_owned()));
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(paths(&report), []);
}

/// A re-split union member that is itself a union comes back with an `html` members pin.
#[test]
fn merge_split_union_member_union_comes_back() {
    let (mut html, oa) = pair();
    let mut inner = html.unions[1].clone();
    inner.name = "PartnerGroup".to_owned();
    html.unions.push(inner);
    let partner = html
        .unions
        .iter_mut()
        .find(|u| u.name == "TransactionPartner")
        .unwrap();
    partner.members.value.push("PartnerGroup".to_owned());
    partner.members.value.push("OriginUser".to_owned());
    let report = cross_check(&html, &oa, &Pins::new());
    assert_eq!(
        paths(&report),
        [("unions.TransactionPartner.members", Class::Structural)]
    );
    let (ir, report) = merge::merge(&html, &oa, None, &pin_all(&report, Side::Html)).unwrap();
    assert!(report.dangling.is_empty(), "{:?}", report.dangling);
    assert!(ir.unions.iter().any(|u| u.name == "PartnerGroup"));
}

/// An `html` members pin whose kept members have no schema mapping takes the HTML discriminator.
#[test]
fn merge_members_pin_falls_back_to_the_html_discriminator() {
    let (mut html, mut oa) = pair();
    let mut chat = oa
        .types
        .iter()
        .find(|t| t.name == "OriginUser")
        .unwrap()
        .clone();
    chat.name = "OriginChat".to_owned();
    oa.types.push(chat);
    let origin = oa.unions.iter_mut().find(|u| u.name == "Origin").unwrap();
    origin.members.value.push("OriginChat".to_owned());
    let only_chat = json!({"value": {"field": "type", "mapping": {"chat": "OriginChat"}}});
    origin.discriminator = Some(serde_json::from_value(only_chat).unwrap());
    let own = json!({"value": {"field": "type", "mapping": {"user": "OriginUser"}}});
    html.unions[1].discriminator = Some(serde_json::from_value(own).unwrap());
    let both = pins(&[
        ("unions.Origin.members", Side::Html),
        ("types.OriginChat", Side::Html),
    ]);
    let (ir, _) = merge::merge(&html, &oa, None, &both).unwrap();
    assert_eq!(
        union(&ir, "Origin").discriminator,
        html.unions[1].discriminator
    );
}

#[test]
fn merge_cli_build_refuses_a_lagging_schema_or_a_merged_snapshot_without_it() {
    let dir = scratch("lagging");
    let cache = cache(&dir, Some("10.5"), true);
    build(&dir, &cache, None).unwrap_err();
    let report: Value = serde_json::from_str(&read(&dir.join("out/report.json"))).unwrap();
    let mut toml = format!("{RETURNS}[resolve]\n");
    for d in report["disagreements"].as_array().unwrap() {
        if d["class"] != "doc" {
            toml.push_str(&format!("{} = \"openapi\"\n", d["path"]));
        }
    }
    std::fs::write(dir.join("overlay/heuristics.toml"), toml).unwrap();
    build(&dir, &cache, None).unwrap();
    // the schema fetched now lags behind the page: the merged 10.5 snapshot stays
    let lagging = self::cache(&dir.join("lagging"), None, true);
    let message = build(&dir, &lagging, None).unwrap_err();
    assert!(message.contains("no schema of 10.5"), "{message}");
    // a merged snapshot that lost its ir.openapi.json is refused too
    std::fs::remove_file(dir.join("snapshots/10.5/ir.openapi.json")).unwrap();
    let message = build(&dir, &lagging, None).unwrap_err();
    assert!(message.contains("has no ir.openapi.json"), "{message}");
}

#[test]
fn ledger_build_checks_the_ledger_and_records_its_digest() {
    use butcher::ledger::{EntityDef, FieldDef, Ledger, RemovedEntity, RemovedField};

    let dir = scratch("ledger");
    let cache = cache(&dir, None, true);
    let ledger = dir.join("ledger.toml");
    let build = |dir: &Path| {
        run(Command::Build(BuildArgs {
            cache: cache.clone(),
            offline: None,
            overlay: dir.join("overlay"),
            snapshots: dir.join("snapshots"),
            previous: None,
            report: dir.join("out/report.json"),
            ledger: ledger.clone(),
        }))
    };
    // the committed (empty) ledger's digest is in every manifest
    std::fs::write(&ledger, butcher::ledger::HEADER).unwrap();
    build(&dir).unwrap();
    let manifest = Manifest::load(&dir.join("snapshots/10.5/manifest.toml")).unwrap();
    let digest = sha256(butcher::ledger::HEADER.as_bytes());
    assert_eq!(manifest.ledger_sha256, Some(digest));

    let ir = Ir::load(&dir.join("snapshots/10.5/ir.json")).unwrap();
    let update = ir
        .types
        .iter()
        .find(|t| t.name == "Update")
        .unwrap()
        .clone();
    let on = toml::value::Date {
        year: 2027,
        month: 3,
        day: 1,
    };
    let entity = RemovedEntity {
        entity: "Update".to_owned(),
        removed_in: "10.5".to_owned(),
        removed_on: on,
        definition: EntityDef::Type(update.clone()),
    };
    let write = |l: &Ledger| std::fs::write(&ledger, l.to_toml().unwrap()).unwrap();
    write(&Ledger {
        removed_entity: vec![entity],
        ..Ledger::default()
    });
    let message = build(&dir).unwrap_err();
    assert!(message.contains("`Update` is in the IR again"), "{message}");
    assert!(!message.contains("run `butcher diff`"), "{message}");

    // a re-added field whose type is gone fails the reference check
    let mut gone = update.fields[0].clone();
    gone.name = "legacy".to_owned();
    gone.ty = Fact::explicit(TypeRef::Ref("Missing".to_owned()));
    write(&Ledger {
        removed_field: vec![RemovedField {
            entity: "Update".to_owned(),
            field: "legacy".to_owned(),
            removed_in: "10.5".to_owned(),
            removed_on: on,
            replacement: None,
            definition: FieldDef::Field(gone),
        }],
        ..Ledger::default()
    });
    let message = build(&dir).unwrap_err();
    assert!(
        message.contains("refers to a missing name: types.Update.fields.legacy: Missing"),
        "{message}"
    );

    // the release drops the owner of an entry: build still passes (the next `diff` adds the removed entity)
    let snapshot = dir.join("snapshots/10.5/ir.json");
    let mut previous = Ir::load(&snapshot).unwrap();
    let mut legacy = update.clone();
    legacy.name = "Legacy".to_owned();
    previous.types.push(legacy.clone());
    previous.write(&snapshot).unwrap();
    let mut old = legacy.fields[0].clone();
    old.name = "old".to_owned();
    write(&Ledger {
        removed_field: vec![RemovedField {
            entity: "Legacy".to_owned(),
            field: "old".to_owned(),
            removed_in: "10.5".to_owned(),
            removed_on: on,
            replacement: None,
            definition: FieldDef::Field(old),
        }],
        ..Ledger::default()
    });
    build(&dir).unwrap();
    let built = Ir::load(&snapshot).unwrap();
    assert!(!built.types.iter().any(|t| t.name == "Legacy"));
    // a rebuild no longer sees the dropped owner: the error says to run `diff` first
    let message = build(&dir).unwrap_err();
    assert!(message.contains("no type `Legacy`"), "{message}");
    assert!(
        message.contains("run `butcher diff` before rebuilding"),
        "{message}"
    );
}

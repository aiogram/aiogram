// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used, clippy::panic)]

//! Parity of the HTML adapter with the legacy Python parser (plan C-03) against
//! `fixtures/html/legacy-10.5.json`, which is derived from the legacy-parsed `.butcher/schema/schema.json` (10.5)
//! with the legacy resolvers (return types, consts, subtype lists) and a digest of every legacy plain description.
//!
//! Telegram edits the live page between releases, so the fixture names the exact page legacy parsed (a Web Archive
//! copy; the legacy parser turns it into that `schema.json` byte for byte) and its sha256. Run:
//! `cargo xtask butcher fetch --html <fixture page.url>`, then
//! `BUTCHER_LIVE=1 cargo test -p butcher html_parity -- --ignored` (or set `BUTCHER_HTML=<page>`).

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use butcher::fetch::{DEFAULT_CACHE, Fetched};
use butcher::ir::{Ir, Prim, TypeRef, Usage};
use butcher::sources::html::{Page, parse, plain};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

const LEGACY: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/tests/fixtures/html/legacy-10.5.json"
);

/// Differences from the legacy output that are intended, as `(difference, reason)`.
const APPROVED: &[(&str, &str)] = &[];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Legacy {
    page: Pinned,
    api_version: String,
    api_date: String,
    types: Vec<Entity>,
    methods: Vec<Entity>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pinned {
    url: String,
    sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Entity {
    name: String,
    section: String,
    plain: String,
    #[serde(default)]
    members: Option<Vec<String>>,
    #[serde(default)]
    returns: Option<String>,
    #[serde(default, alias = "params")]
    fields: Vec<Row>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Row {
    name: String,
    #[serde(rename = "type")]
    ty: String,
    required: bool,
    plain: String,
    #[serde(default, rename = "const")]
    constant: Option<String>,
}

fn sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn digest(text: &str) -> String {
    sha256(text.as_bytes())[..12].to_owned()
}

/// The legacy type-string spelling of a type.
fn render(t: &TypeRef) -> String {
    match t {
        TypeRef::Prim(p) => match p {
            Prim::Int | Prim::Int32 | Prim::Int64 => "Integer",
            Prim::Float => "Float",
            Prim::String => "String",
            Prim::Bool => "Boolean",
            Prim::True => "True",
        }
        .to_owned(),
        TypeRef::Ref(name) => name.clone(),
        TypeRef::Array(item) => format!("Array of {}", render(item)),
        TypeRef::Union(items) => items.iter().map(render).collect::<Vec<_>>().join(" or "),
    }
}

/// Legacy `normalize_type_annotation`: a type field's description loses its first 10 chars after `Optional`.
fn field_plain(doc: &str) -> String {
    let text = plain(doc);
    if text.starts_with("Optional") {
        text.chars().skip(10).collect()
    } else {
        text
    }
}

fn page() -> PathBuf {
    // cargo runs tests in the package directory: a relative path is relative to the repository root
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    if let Some(path) = std::env::var_os("BUTCHER_HTML") {
        return root.join(path);
    }
    let cache = root.join(DEFAULT_CACHE);
    let fetched = Fetched::load(&cache).unwrap_or_else(|e| {
        panic!("{e}: run `cargo xtask butcher fetch` first, or set BUTCHER_HTML")
    });
    cache.join(fetched.sources.html.sha256.unwrap())
}

fn differences(ir: &Ir, legacy: &Legacy) -> Vec<String> {
    let mut out = Vec::new();
    let header = (
        ir.header.api_version.as_str(),
        ir.header.api_date.as_deref(),
    );
    if header != (legacy.api_version.as_str(), Some(legacy.api_date.as_str())) {
        out.push(format!(
            "header: {header:?}, legacy {} {}",
            legacy.api_version, legacy.api_date
        ));
    }
    let types: BTreeMap<&str, _> = ir.types.iter().map(|t| (t.name.as_str(), t)).collect();
    let unions: BTreeMap<&str, _> = ir.unions.iter().map(|u| (u.name.as_str(), u)).collect();
    let methods: BTreeMap<&str, _> = ir.methods.iter().map(|m| (m.name.as_str(), m)).collect();

    let order = |names: Vec<&str>, legacy: Vec<&str>, what: &str, out: &mut Vec<String>| {
        if names != legacy {
            out.push(format!("{what} order: {names:?}\n  legacy {legacy:?}"));
        }
    };
    let ours: Vec<&str> = ir.types.iter().map(|t| t.name.as_str()).collect();
    let theirs: Vec<&str> = legacy
        .types
        .iter()
        .filter(|e| e.members.is_none())
        .map(|e| e.name.as_str())
        .collect();
    order(ours, theirs, "types", &mut out);
    let ours: Vec<&str> = ir.unions.iter().map(|u| u.name.as_str()).collect();
    let theirs: Vec<&str> = legacy
        .types
        .iter()
        .filter(|e| e.members.is_some())
        .map(|e| e.name.as_str())
        .collect();
    order(ours, theirs, "unions", &mut out);
    let ours: Vec<&str> = ir.methods.iter().map(|m| m.name.as_str()).collect();
    let theirs: Vec<&str> = legacy.methods.iter().map(|e| e.name.as_str()).collect();
    order(ours, theirs, "methods", &mut out);

    for e in &legacy.types {
        if let Some(members) = &e.members {
            let Some(u) = unions.get(e.name.as_str()) else {
                continue;
            };
            if u.section.as_deref() != Some(e.section.as_str()) {
                out.push(format!(
                    "{}: section {:?}, legacy {:?}",
                    e.name, u.section, e.section
                ));
            }
            if digest(&plain(&u.doc)) != e.plain {
                out.push(format!("{}: plain {:?}", e.name, plain(&u.doc)));
            }
            if &u.members.value != members {
                out.push(format!(
                    "{}: members {:?}, legacy {members:?}",
                    e.name, u.members.value
                ));
            }
            continue;
        }
        let Some(t) = types.get(e.name.as_str()) else {
            continue;
        };
        if t.section.as_deref() != Some(e.section.as_str()) {
            out.push(format!(
                "{}: section {:?}, legacy {:?}",
                e.name, t.section, e.section
            ));
        }
        if digest(&plain(&t.doc)) != e.plain {
            out.push(format!("{}: plain {:?}", e.name, plain(&t.doc)));
        }
        let names: Vec<&str> = t.fields.iter().map(|f| f.name.as_str()).collect();
        let theirs: Vec<&str> = e.fields.iter().map(|f| f.name.as_str()).collect();
        if names != theirs {
            out.push(format!("{}: fields {names:?}, legacy {theirs:?}", e.name));
            continue;
        }
        for (f, r) in t.fields.iter().zip(&e.fields) {
            let at = format!("{}.{}", e.name, f.name);
            let usage: &Usage = f.request.as_ref().or(f.response.as_ref()).unwrap();
            if render(&f.ty.value) != r.ty {
                out.push(format!(
                    "{at}: type {}, legacy {}",
                    render(&f.ty.value),
                    r.ty
                ));
            }
            if usage.required.value != r.required {
                out.push(format!(
                    "{at}: required {}, legacy {}",
                    usage.required.value, r.required
                ));
            }
            let constant = usage.constant.as_ref().map(|c| c.value.clone());
            if constant != r.constant.clone().map(Value::String) {
                out.push(format!("{at}: const {constant:?}, legacy {:?}", r.constant));
            }
            if digest(&field_plain(&f.doc)) != r.plain {
                out.push(format!("{at}: plain {:?}", field_plain(&f.doc)));
            }
        }
    }
    for e in &legacy.methods {
        let Some(m) = methods.get(e.name.as_str()) else {
            continue;
        };
        if m.section.as_deref() != Some(e.section.as_str()) {
            out.push(format!(
                "{}: section {:?}, legacy {:?}",
                e.name, m.section, e.section
            ));
        }
        if digest(&plain(&m.doc)) != e.plain {
            out.push(format!("{}: plain {:?}", e.name, plain(&m.doc)));
        }
        if Some(render(&m.returns.value)) != e.returns {
            out.push(format!(
                "{}: returns {}, legacy {:?}",
                e.name,
                render(&m.returns.value),
                e.returns
            ));
        }
        let names: Vec<&str> = m.params.iter().map(|p| p.name.as_str()).collect();
        let theirs: Vec<&str> = e.fields.iter().map(|f| f.name.as_str()).collect();
        if names != theirs {
            out.push(format!("{}: params {names:?}, legacy {theirs:?}", e.name));
            continue;
        }
        for (p, r) in m.params.iter().zip(&e.fields) {
            let at = format!("{}.{}", e.name, p.name);
            if render(&p.ty.value) != r.ty {
                out.push(format!(
                    "{at}: type {}, legacy {}",
                    render(&p.ty.value),
                    r.ty
                ));
            }
            if p.required.value != r.required {
                out.push(format!(
                    "{at}: required {}, legacy {}",
                    p.required.value, r.required
                ));
            }
            if digest(&plain(&p.doc)) != r.plain {
                out.push(format!("{at}: plain {:?}", plain(&p.doc)));
            }
        }
    }
    out
}

#[test]
#[ignore = "needs a cached fetch of the live page: BUTCHER_LIVE=1"]
fn html_parity() {
    if std::env::var_os("BUTCHER_LIVE").is_none() {
        return;
    }
    let legacy: Legacy = serde_json::from_str(&std::fs::read_to_string(LEGACY).unwrap()).unwrap();
    let path = page();
    let text = std::fs::read_to_string(&path).unwrap();
    let (url, want) = (&legacy.page.url, &legacy.page.sha256);
    assert_eq!(
        &sha256(text.as_bytes()),
        want,
        "{}: not the page the fixture was derived from: {url}",
        path.display()
    );
    let ir = parse(
        Page {
            path: &path,
            text: &text,
        },
        None,
        &BTreeMap::new(),
    )
    .unwrap_or_else(|errors| {
        panic!(
            "{}",
            errors
                .iter()
                .map(ToString::to_string)
                .collect::<Vec<_>>()
                .join("\n")
        )
    });
    let diffs = differences(&ir, &legacy);
    let unapproved: Vec<&String> = diffs
        .iter()
        .filter(|d| !APPROVED.iter().any(|(a, _)| a == d))
        .collect();
    let stale: Vec<&str> = APPROVED
        .iter()
        .map(|(a, _)| *a)
        .filter(|a| !diffs.iter().any(|d| d == a))
        .collect();
    assert!(
        unapproved.is_empty() && stale.is_empty(),
        "unapproved: {unapproved:#?}\nstale approvals: {stale:#?}"
    );
    assert_eq!(
        (ir.types.len() + ir.unions.len(), ir.methods.len()),
        (426, 194)
    );
}

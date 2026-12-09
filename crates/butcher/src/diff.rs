//! `butcher diff <old> <new>` (C-10): what changed between two snapshots' `ir.json`, the ledger entries for what
//! was removed, the CHANGES / PR-body drafts and the `api-ledger` migration registry records (PD-13).
//!
//! - A change is `added`, `removed` or `changed` at a path: `types.X`, `types.X.fields.f`, `methods.m.params.p`,
//!   `methods.m` (`returns`), `enums.E.values.<json>`, `unions.U.members.M`, `errors.<code>.<message>`. `changed`
//!   lists what differs: `type`, `required`, `direction`, `values`, `returns`. Docs are not compared.
//! - Removed types, methods, unions and enums become `[[removed_entity]]`; removed fields and params of an entity that
//!   is still there become `[[removed_field]]`. Enum and union member removals are reported only.
//! - `ErrorReason` (PD-24): a removed error message named in the overlay's `errors.toml` is a rename candidate; the
//!   added messages of the same code are listed with it.

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;
use toml::value::Date;

use crate::ir::{self, Ir};
use crate::ledger::{self, EntityDef, FieldDef, Ledger, RemovedEntity, RemovedField};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Added,
    Removed,
    Changed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Change {
    pub change: Kind,
    pub path: String,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub what: Vec<&'static str>,
}

/// A removed error message the overlay names, with the messages of its code that appeared.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Rename {
    pub code: i32,
    pub message: String,
    pub name: String,
    pub candidates: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Changes {
    pub old: String,
    pub new: String,
    pub changes: Vec<Change>,
    pub renames: Vec<Rename>,
}

impl Change {
    /// `Message`, `Message.foo`, `sendMessage.chat_id`, `Status."x"`; errors keep their path.
    pub fn name(&self) -> String {
        let parts: Vec<&str> = self.path.splitn(4, '.').collect();
        match parts.as_slice() {
            [kind, entity, _, item] if *kind != "errors" => format!("{entity}.{item}"),
            [kind, entity] if *kind != "errors" => (*entity).to_owned(),
            _ => self.path.clone(),
        }
    }
}

/// The change list between two IRs; `error_names` is the overlay's `errors.toml` `[names]` (message -> member).
pub fn compare(old: &Ir, new: &Ir, error_names: &BTreeMap<String, String>) -> Changes {
    let mut out = Vec::new();
    walk(
        &mut out,
        "types",
        &old.types,
        &new.types,
        |t| &t.name,
        |out, base, a, b| {
            if a.direction.value != b.direction.value {
                out.push(changed(base.clone(), vec!["direction"]));
            }
            walk(
                out,
                &format!("{base}.fields"),
                &a.fields,
                &b.fields,
                |f| &f.name,
                |out, at, a, b| {
                    let mut what = Vec::new();
                    if a.ty.value != b.ty.value {
                        what.push("type");
                    }
                    if a.request.is_some() != b.request.is_some()
                        || a.response.is_some() != b.response.is_some()
                    {
                        what.push("direction");
                    }
                    let required = |u: &Option<ir::Usage>| u.as_ref().map(|u| u.required.value);
                    if required(&a.request) != required(&b.request)
                        || required(&a.response) != required(&b.response)
                    {
                        what.push("required");
                    }
                    if values(&a.values) != values(&b.values) {
                        what.push("values");
                    }
                    if !what.is_empty() {
                        out.push(changed(at, what));
                    }
                },
            );
        },
    );
    walk(
        &mut out,
        "methods",
        &old.methods,
        &new.methods,
        |m| &m.name,
        |out, base, a, b| {
            if a.returns.value != b.returns.value {
                out.push(changed(base.clone(), vec!["returns"]));
            }
            walk(
                out,
                &format!("{base}.params"),
                &a.params,
                &b.params,
                |p| &p.name,
                |out, at, a, b| {
                    let mut what = Vec::new();
                    if a.ty.value != b.ty.value {
                        what.push("type");
                    }
                    if a.required.value != b.required.value {
                        what.push("required");
                    }
                    if values(&a.values) != values(&b.values) {
                        what.push("values");
                    }
                    if !what.is_empty() {
                        out.push(changed(at, what));
                    }
                },
            );
        },
    );
    walk(
        &mut out,
        "enums",
        &old.enums,
        &new.enums,
        |e| &e.name,
        |out, base, a, b| {
            let json = |e: &ir::Enum| {
                e.values
                    .value
                    .iter()
                    .map(|v| v.to_string())
                    .collect::<Vec<_>>()
            };
            members(out, &format!("{base}.values"), &json(a), &json(b));
        },
    );
    walk(
        &mut out,
        "unions",
        &old.unions,
        &new.unions,
        |u| &u.name,
        |out, base, a, b| {
            members(
                out,
                &format!("{base}.members"),
                &a.members.value,
                &b.members.value,
            );
            let json = |u: &ir::Union| {
                let other = u.other.iter().map(serde_json::to_value);
                other
                    .map(|v| v.unwrap_or_default().to_string())
                    .collect::<Vec<_>>()
            };
            members(out, &format!("{base}.other"), &json(a), &json(b));
        },
    );

    // a name that changed kind (a type that became a union) is one change, not a removal and an addition
    let top = |c: &Change, kind: Kind| (c.change == kind).then(|| top_name(&c.path)).flatten();
    let count = |kind: Kind| {
        let mut n: BTreeMap<String, usize> = BTreeMap::new();
        out.iter()
            .filter_map(|c| top(c, kind))
            .for_each(|name| *n.entry(name).or_default() += 1);
        n
    };
    // only one removal and one addition of the name: anything else stays listed as it is
    let (removed, added) = (count(Kind::Removed), count(Kind::Added));
    let moved: BTreeSet<String> = added
        .into_iter()
        .filter(|(name, n)| *n == 1 && removed.get(name) == Some(&1))
        .map(|(name, _)| name)
        .collect();
    out.retain(|c| top(c, Kind::Removed).is_none_or(|n| !moved.contains(&n)));
    for c in &mut out {
        if top(c, Kind::Added).is_some_and(|n| moved.contains(&n)) {
            (c.change, c.what) = (Kind::Changed, vec!["kind"]);
        }
    }

    let messages = |ir: &Ir| -> BTreeSet<(i32, String)> {
        ir.errors
            .iter()
            .map(|e| (e.code, e.message.clone()))
            .collect()
    };
    let (before, after) = (messages(old), messages(new));
    let mut renames = Vec::new();
    for (code, message) in after.difference(&before) {
        out.push(Change {
            change: Kind::Added,
            path: format!("errors.{code}.{message}"),
            what: Vec::new(),
        });
    }
    for (code, message) in before.difference(&after) {
        out.push(Change {
            change: Kind::Removed,
            path: format!("errors.{code}.{message}"),
            what: Vec::new(),
        });
        if let Some(name) = error_names.get(message) {
            let candidates = after.difference(&before).filter(|(c, _)| c == code);
            renames.push(Rename {
                code: *code,
                message: message.clone(),
                name: name.clone(),
                candidates: candidates.map(|(_, m)| m.clone()).collect(),
            });
        }
    }
    Changes {
        old: old.header.api_version.clone(),
        new: new.header.api_version.clone(),
        changes: out,
        renames,
    }
}

/// `X` of an entity path `types.X`; `None` for a deeper path.
fn top_name(path: &str) -> Option<String> {
    let (_, name) = path.split_once('.')?;
    (!name.contains('.')).then(|| name.to_owned())
}

fn changed(path: String, what: Vec<&'static str>) -> Change {
    Change {
        change: Kind::Changed,
        path,
        what,
    }
}

fn values(v: &Option<ir::Fact<Vec<serde_json::Value>>>) -> Option<&Vec<serde_json::Value>> {
    v.as_ref().map(|f| &f.value)
}

/// Added and removed items of two named lists, by name, then `both` on the items in both.
fn walk<T>(
    out: &mut Vec<Change>,
    base: &str,
    old: &[T],
    new: &[T],
    name: impl Fn(&T) -> &String,
    mut both: impl FnMut(&mut Vec<Change>, String, &T, &T),
) {
    let index = |items: &'_ [T]| -> BTreeMap<String, usize> {
        items
            .iter()
            .enumerate()
            .map(|(i, x)| (name(x).clone(), i))
            .collect()
    };
    let (a, b) = (index(old), index(new));
    for key in a.keys().chain(b.keys()).collect::<BTreeSet<_>>() {
        let path = format!("{base}.{key}");
        match (a.get(key), b.get(key)) {
            (Some(&i), Some(&j)) => both(out, path, &old[i], &new[j]),
            (Some(_), None) => out.push(Change {
                change: Kind::Removed,
                path,
                what: Vec::new(),
            }),
            _ => out.push(Change {
                change: Kind::Added,
                path,
                what: Vec::new(),
            }),
        }
    }
}

fn members(out: &mut Vec<Change>, base: &str, old: &[String], new: &[String]) {
    let (a, b): (BTreeSet<_>, BTreeSet<_>) = (old.iter().collect(), new.iter().collect());
    for m in b.difference(&a) {
        out.push(Change {
            change: Kind::Added,
            path: format!("{base}.{m}"),
            what: Vec::new(),
        });
    }
    for m in a.difference(&b) {
        out.push(Change {
            change: Kind::Removed,
            path: format!("{base}.{m}"),
            what: Vec::new(),
        });
    }
}

/// Ledger entries for what `new` lost against `old`, removed in `new`'s version on `removed_on`.
pub fn removals(old: &Ir, new: &Ir, removed_on: Date) -> Ledger {
    let version = &new.header.api_version;
    let entity = |definition: EntityDef| RemovedEntity {
        entity: definition.name().to_owned(),
        removed_in: version.clone(),
        removed_on,
        definition,
    };
    let field = |owner: &str, definition: FieldDef| RemovedField {
        entity: owner.to_owned(),
        field: definition.name().to_owned(),
        removed_in: version.clone(),
        removed_on,
        replacement: None,
        definition,
    };
    let mut ledger = Ledger::default();
    // a name that changed kind (a type that became a union) is not removed
    let gone = |name: &str| !ledger::has_entity(new, name);
    for t in &old.types {
        match new.types.iter().find(|n| n.name == t.name) {
            None if gone(&t.name) => ledger
                .removed_entity
                .push(entity(EntityDef::Type(t.clone()))),
            None => {}
            Some(n) => ledger.removed_field.extend(
                t.fields
                    .iter()
                    .filter(|f| !n.fields.iter().any(|x| x.name == f.name))
                    .map(|f| field(&t.name, FieldDef::Field(f.clone()))),
            ),
        }
    }
    for m in &old.methods {
        match new.methods.iter().find(|n| n.name == m.name) {
            None if gone(&m.name) => ledger
                .removed_entity
                .push(entity(EntityDef::Method(m.clone()))),
            None => {}
            Some(n) => ledger.removed_field.extend(
                m.params
                    .iter()
                    .filter(|p| !n.params.iter().any(|x| x.name == p.name))
                    .map(|p| field(&m.name, FieldDef::Param(p.clone()))),
            ),
        }
    }
    for u in old.unions.iter().filter(|u| gone(&u.name)) {
        ledger
            .removed_entity
            .push(entity(EntityDef::Union(u.clone())));
    }
    for e in old.enums.iter().filter(|e| gone(&e.name)) {
        ledger
            .removed_entity
            .push(entity(EntityDef::Enum(e.clone())));
    }
    ledger
}

/// `added` merged into `ledger`, skipping entries it already has (a re-run of the same diff adds nothing); returns
/// the entries actually added.
pub fn extend(ledger: &mut Ledger, added: Ledger) -> Ledger {
    let mut fresh = Ledger::default();
    for e in added.removed_entity {
        if !ledger.removed_entity.iter().any(|x| x.entity == e.entity) {
            ledger.removed_entity.push(e.clone());
            fresh.removed_entity.push(e);
        }
    }
    for e in added.removed_field {
        if !ledger
            .removed_field
            .iter()
            .any(|x| x.entity == e.entity && x.field == e.field)
        {
            ledger.removed_field.push(e.clone());
            fresh.removed_field.push(e);
        }
    }
    fresh
}

/// Labels of the entries of `ledger` whose item `ir` has again (R28: reported, never dropped here).
pub fn returned(ledger: &Ledger, ir: &Ir) -> Vec<String> {
    let has_field = |e: &RemovedField| {
        let in_type = ir.types.iter().find(|t| t.name == e.entity);
        let in_method = ir.methods.iter().find(|m| m.name == e.entity);
        in_type.is_some_and(|t| t.fields.iter().any(|f| f.name == e.field))
            || in_method.is_some_and(|m| m.params.iter().any(|p| p.name == e.field))
    };
    let fields = ledger
        .removed_field
        .iter()
        .filter(|e| has_field(e))
        .map(RemovedField::label);
    let entities = ledger
        .removed_entity
        .iter()
        .filter(|e| ledger::has_entity(ir, &e.entity))
        .map(|e| e.entity.clone());
    fields.chain(entities).collect()
}

// ---------------------------------------------------------------------------------------------------------------
// the api-ledger registry records

pub const FIRST_ID: u32 = 4800;
pub const LAST_ID: u32 = 4999;

/// One `api-ledger` record: a removed entity (`fields` empty) or an entity's removed fields.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Record {
    pub id: u32,
    pub entity: String,
    pub fields: Vec<String>,
    pub removed_in: String,
    /// A method or its params: `client`; everything else: `types`.
    pub area: &'static str,
    /// The registry already has a record with this title (a re-run of the same diff): nothing to append.
    pub existing: bool,
}

impl Record {
    pub fn title(&self) -> String {
        let what = if self.fields.is_empty() {
            self.entity.clone()
        } else {
            let names: Vec<String> = self
                .fields
                .iter()
                .map(|f| format!("{}.{f}", self.entity))
                .collect();
            names.join(", ")
        };
        format!("Bot API {what} removed in {}", self.removed_in)
    }

    /// The `[[entry]]` block, in the key order of `registry.toml`.
    pub fn to_toml(&self) -> String {
        let id = format!("AG{}", self.id);
        let quote = |s: &str| toml::Value::String(s.to_owned()).to_string();
        let fields: Vec<String> = self.fields.iter().map(|f| quote(f)).collect();
        // ponytail: one fixed replacement: a fresh ledger entry has none yet; it reads after "use" in the 3.x message
        format!(
            "[[entry]]\nid = \"{id}\"\nkind = \"api-ledger\"\ntitle = {}\ndecisions = [\"D6\", \"D72\", \"R28\"]\n\
             area = \"{}\"\nchange = \"removed\"\nreplacement = \"nothing: the Bot API no longer has it\"\ndetection = \"definite\"\n\
             confidence = \"high\"\ncodemod = \"none\"\nsuppress = \"aiogram: ignore[{id}]\"\ngate = false\n\
             generated = true\nfields = [{}]\nwarn_3x = {{ site = \"none\", target = \"\", since = \"\" }}\n",
            quote(&self.title()),
            self.area,
            fields.join(", ")
        )
    }
}

/// The registry's `api-ledger` records (title -> id) and the next free id of their block.
fn ledger_block(registry: &str) -> Result<(BTreeMap<String, u32>, u32), String> {
    let parsed: toml::Table = toml::from_str(registry).map_err(|e| format!("registry: {e}"))?;
    let entries = parsed.get("entry").and_then(toml::Value::as_array);
    let str_of =
        |e: &toml::Value, key: &str| e.get(key).and_then(toml::Value::as_str).map(str::to_owned);
    let mut known = BTreeMap::new();
    let mut last = None;
    for e in entries.into_iter().flatten() {
        let id = str_of(e, "id").and_then(|id| id.strip_prefix("AG")?.parse::<u32>().ok());
        let Some(id) = id.filter(|n| (FIRST_ID..=LAST_ID).contains(n)) else {
            continue;
        };
        last = last.max(Some(id));
        if str_of(e, "kind").as_deref() == Some("api-ledger") {
            known.extend(str_of(e, "title").map(|title| (title, id)));
        }
    }
    Ok((known, last.map_or(FIRST_ID, |n| n + 1)))
}

/// The next free id of the api-ledger block in a registry's text.
pub fn next_id(registry: &str) -> Result<u32, String> {
    let (_, next) = ledger_block(registry)?;
    if next > LAST_ID {
        return Err(format!(
            "the api-ledger block AG{FIRST_ID}-AG{LAST_ID} is full"
        ));
    }
    Ok(next)
}

/// One record per entity with removed fields, then one per removed entity. An `api-ledger` record whose title
/// `registry` already has keeps that id (`existing`); the others get the next free ids of the block.
pub fn records(entries: &Ledger, registry: &str) -> Result<Vec<Record>, String> {
    let (known, _) = ledger_block(registry)?;
    let mut next = next_id(registry)?;
    let mut groups: BTreeMap<(&str, &str), (Vec<String>, &'static str)> = BTreeMap::new();
    for e in &entries.removed_field {
        let area = match e.definition {
            FieldDef::Field(_) => "types",
            FieldDef::Param(_) => "client",
        };
        let group = groups
            .entry((&e.entity, &e.removed_in))
            .or_insert((Vec::new(), area));
        group.0.push(e.field.clone());
    }
    let mut out: Vec<Record> = groups
        .into_iter()
        .map(|((entity, removed_in), (fields, area))| Record {
            id: 0,
            entity: entity.to_owned(),
            fields,
            removed_in: removed_in.to_owned(),
            area,
            existing: false,
        })
        .collect();
    out.extend(entries.removed_entity.iter().map(|e| Record {
        id: 0,
        entity: e.entity.clone(),
        fields: Vec::new(),
        removed_in: e.removed_in.clone(),
        area: match e.definition {
            EntityDef::Method(_) => "client",
            _ => "types",
        },
        existing: false,
    }));
    for record in &mut out {
        match known.get(&record.title()) {
            Some(&id) => (record.id, record.existing) = (id, true),
            None if next > LAST_ID => {
                return Err(format!(
                    "the api-ledger block AG{FIRST_ID}-AG{LAST_ID} is full"
                ));
            }
            None => (record.id, next) = (next, next + 1),
        }
    }
    Ok(out)
}

// ---------------------------------------------------------------------------------------------------------------
// drafts

/// `CHANGES/<id>.misc.rst` draft: one line each for the additions, the changes and the removals the ledger does not
/// keep (enum values, union members), then one per ledger entry of this diff.
pub fn changelog(changes: &Changes, entries: &Ledger) -> String {
    let names = |kind: Kind| -> Vec<String> {
        let picked = changes
            .changes
            .iter()
            .filter(|c| c.change == kind && !c.path.starts_with("errors."));
        picked.map(|c| format!("``{}``", c.name())).collect()
    };
    let mut lines = Vec::new();
    let added = names(Kind::Added);
    if !added.is_empty() {
        lines.push(format!(
            "Added from Bot API {}: {}.",
            changes.new,
            added.join(", ")
        ));
    }
    let changed = names(Kind::Changed);
    if !changed.is_empty() {
        lines.push(format!(
            "Changed in Bot API {}: {}.",
            changes.new,
            changed.join(", ")
        ));
    }
    let kept: Vec<String> = entries
        .removed_field
        .iter()
        .map(RemovedField::label)
        .chain(entries.removed_entity.iter().map(|e| e.entity.clone()))
        .collect();
    let dropped: Vec<String> = names(Kind::Removed)
        .into_iter()
        .filter(|n| !kept.iter().any(|k| *n == format!("``{k}``")))
        .collect();
    if !dropped.is_empty() {
        lines.push(format!(
            "Removed from Bot API {}: {}.",
            changes.new,
            dropped.join(", ")
        ));
    }
    for label in kept {
        lines.push(format!(
            "``{label}`` was removed from Bot API {}; it stays, deprecated, until the compat ledger drops it.",
            changes.new
        ));
    }
    lines.iter().map(|l| format!("{l}\n")).collect()
}

/// The PR body draft.
pub fn pr_body(
    changes: &Changes,
    entries: &Ledger,
    records: &[Record],
    returned: &[String],
) -> String {
    let mut out = format!(
        "Bot API {} -> {}.\n\n## Changes\n\n",
        changes.old, changes.new
    );
    for c in &changes.changes {
        let kind = match c.change {
            Kind::Added => "added",
            Kind::Removed => "removed",
            Kind::Changed => "changed",
        };
        let what = if c.what.is_empty() {
            String::new()
        } else {
            format!(" ({})", c.what.join(", "))
        };
        out.push_str(&format!("- {kind} `{}`{what}\n", c.path));
    }
    out.push_str("\n## Compat ledger\n\n");
    for e in &entries.removed_field {
        out.push_str(&format!("- removed_field `{}`\n", e.label()));
    }
    for e in &entries.removed_entity {
        out.push_str(&format!("- removed_entity `{}`\n", e.entity));
    }
    out.push_str("\n## Migration registry\n\n");
    for r in records {
        out.push_str(&format!("- AG{}: {}\n", r.id, r.title()));
    }
    if !changes.renames.is_empty() {
        out.push_str("\n## ErrorReason renames\n\n");
        for r in &changes.renames {
            let candidates: Vec<String> = r.candidates.iter().map(|c| format!("`{c}`")).collect();
            let candidates = if candidates.is_empty() {
                "no added message with that code".to_owned()
            } else {
                candidates.join(", ")
            };
            out.push_str(&format!(
                "- `{}` ({} `{}`): {candidates}\n",
                r.name, r.code, r.message
            ));
        }
    }
    if !returned.is_empty() {
        out.push_str("\n## Back upstream (delete these ledger entries by hand)\n\n");
        for label in returned {
            out.push_str(&format!("- `{label}`\n"));
        }
    }
    out
}

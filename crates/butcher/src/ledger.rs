//! The compat ledger (C-10, v4/research/02 §4): `butcher/ledger.toml` lists the Bot API fields and entities removed
//! upstream that aiogram still ships, deprecated.
//!
//! - `[[removed_field]]`: `entity` (a type or method), `field` (a field or param), `removed_in` (the first Bot API
//!   version without it), `removed_on` (that version's date), optional `replacement`, and `definition`, the last IR
//!   node as a table tagged with its kind (`{ field = ... }` or `{ param = ... }`).
//! - `[[removed_entity]]`: `entity`, `removed_in`, `removed_on`, `definition` (`{ type | method | union | enum = ... }`).
//!   It covers its fields: they get no entries of their own.
//!
//! The snapshot keeps the current version only, so the stored definition is the one place the removed node survives.
//! `cargo xtask butcher diff` appends entries; nothing removes one but a hand edit (R28: no implicit drop).
//! [`apply`] re-adds every entry to an IR with [`Deprecated`] set, after the merge and before C-09's resolve; the
//! committed `ir.json` never holds such a node. An entry is due for removal once 12 months have passed since
//! `removed_on` and the current Bot API major version is at least 2 above `removed_in`'s (D6c, [`Ledger::due`]).

use std::collections::BTreeSet;
use std::path::Path;

use serde::{Deserialize, Serialize};
use toml::value::Date;

use crate::Error;
use crate::ir::{self, Deprecated, Ir};

/// The whole committed file at the 4.0 reset (R28); [`Ledger::to_toml`] starts every ledger with it.
pub const HEADER: &str = "\
# Compat ledger (v4/research/02 §4): Bot API fields and entities removed upstream, kept deprecated.
# Written by `cargo xtask butcher diff`; empty at 4.0 (R28 reset). Schema: crates/butcher/src/ledger.rs.
# An entry is due once 12 months have passed since `removed_on` and the Bot API major version is 2 above
# `removed_in`'s; `cargo xtask butcher check` lists due entries. Dropping one is a PR that deletes it.
";

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Ledger {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub removed_field: Vec<RemovedField>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub removed_entity: Vec<RemovedEntity>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RemovedField {
    /// Wire name of the type or method.
    pub entity: String,
    /// Wire name of the field or param.
    pub field: String,
    pub removed_in: String,
    pub removed_on: Date,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub replacement: Option<String>,
    pub definition: FieldDef,
}

// ponytail: unboxed; a ledger holds a handful of entries, so the variant size difference costs nothing
#[allow(clippy::large_enum_variant)]
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum FieldDef {
    Field(ir::Field),
    Param(ir::Param),
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RemovedEntity {
    pub entity: String,
    pub removed_in: String,
    pub removed_on: Date,
    pub definition: EntityDef,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum EntityDef {
    Type(ir::Type),
    Method(ir::Method),
    Union(ir::Union),
    Enum(ir::Enum),
}

impl EntityDef {
    pub fn name(&self) -> &str {
        match self {
            EntityDef::Type(t) => &t.name,
            EntityDef::Method(m) => &m.name,
            EntityDef::Union(u) => &u.name,
            EntityDef::Enum(e) => &e.name,
        }
    }
}

impl FieldDef {
    pub fn name(&self) -> &str {
        match self {
            FieldDef::Field(f) => &f.name,
            FieldDef::Param(p) => &p.name,
        }
    }
}

impl RemovedField {
    /// `Message.foo`
    pub fn label(&self) -> String {
        format!("{}.{}", self.entity, self.field)
    }

    fn deprecated(&self) -> Deprecated {
        deprecated(&self.removed_in, self.removed_on, self.replacement.clone())
    }
}

impl RemovedEntity {
    fn deprecated(&self) -> Deprecated {
        deprecated(&self.removed_in, self.removed_on, None)
    }
}

fn deprecated(removed_in: &str, removed_on: Date, replacement: Option<String>) -> Deprecated {
    Deprecated {
        removed_in: removed_in.to_owned(),
        removed_on: removed_on.to_string(),
        replacement,
    }
}

impl Ledger {
    /// Reads the file with the schema enforced (`deny_unknown_fields`); [`Ledger::check`] validates the references.
    pub fn load(path: &Path) -> Result<Ledger, Error> {
        crate::overlay::parse(path)
    }

    pub fn is_empty(&self) -> bool {
        self.removed_field.is_empty() && self.removed_entity.is_empty()
    }

    /// Every broken rule against the current (merged) IR, as `removed_field[0]: message`; empty means valid. An
    /// entry whose item is back upstream fails here until it is deleted by hand (R28).
    pub fn check(&self, ir: &Ir) -> Vec<String> {
        let mut out = Vec::new();
        let mut full = ir.clone();
        let mut seen = BTreeSet::new();
        for (i, e) in self.removed_entity.iter().enumerate() {
            let mut err = |m: String| out.push(format!("removed_entity[{i}] ({}): {m}", e.entity));
            if let Err(m) = major(&e.removed_in) {
                err(m);
            }
            if e.definition.name() != e.entity {
                err(format!("definition is `{}`", e.definition.name()));
            }
            if !seen.insert((e.entity.clone(), String::new())) {
                err("duplicate entry".to_owned());
            }
            if let Err(m) = add_entity(&mut full, e) {
                err(m);
            }
        }
        for (i, e) in self.removed_field.iter().enumerate() {
            let mut err = |m: String| out.push(format!("removed_field[{i}] ({}): {m}", e.label()));
            if let Err(m) = major(&e.removed_in) {
                err(m);
            }
            if e.definition.name() != e.field {
                err(format!("definition is `{}`", e.definition.name()));
            }
            if !seen.insert((e.entity.clone(), e.field.clone())) {
                err("duplicate entry".to_owned());
            }
            if let Err(m) = add_field(&mut full, e) {
                err(m);
            }
        }
        out
    }

    /// The exact bytes [`Ledger::write`] writes: [`HEADER`], then the entries sorted by entity and field.
    pub fn to_toml(&self) -> Result<String, Error> {
        let mut sorted = self.clone();
        sorted
            .removed_field
            .sort_by(|a, b| (&a.entity, &a.field).cmp(&(&b.entity, &b.field)));
        sorted
            .removed_entity
            .sort_by(|a, b| a.entity.cmp(&b.entity));
        if sorted.is_empty() {
            return Ok(HEADER.to_owned());
        }
        // TOML has no null: a definition holding a JSON `null` value cannot be stored (Bot API sources have none)
        let body = toml::to_string(&sorted).map_err(|e| Error::Encode(format!("ledger: {e}")))?;
        Ok(format!("{HEADER}\n{body}"))
    }

    pub fn write(&self, path: &Path) -> Result<(), Error> {
        crate::write(path, &self.to_toml()?)
    }

    /// Labels (`Message.foo`, `OldType`) of the entries due for removal under Bot API `current` on `today`, fields
    /// first, in file order.
    pub fn due(&self, current: &str, today: Date) -> Result<Vec<String>, String> {
        let current = major(current)?;
        let fields = self
            .removed_field
            .iter()
            .filter(|e| is_due(&e.removed_in, e.removed_on, current, today))
            .map(RemovedField::label);
        let entities = self
            .removed_entity
            .iter()
            .filter(|e| is_due(&e.removed_in, e.removed_on, current, today))
            .map(|e| e.entity.clone());
        Ok(fields.chain(entities).collect())
    }
}

/// The major of a Bot API version `"X.Y"`.
pub fn major(version: &str) -> Result<u32, String> {
    let parsed = version
        .split_once('.')
        .and_then(|(major, minor)| Some((major.parse::<u32>().ok()?, minor.parse::<u32>().ok()?)));
    parsed
        .map(|(major, _)| major)
        .ok_or_else(|| format!("`{version}` is not a Bot API version `X.Y`"))
}

/// Both halves of the D6c window: 12 calendar months since `removed_on`, and 2 Bot API majors since `removed_in`.
pub fn is_due(removed_in: &str, removed_on: Date, current_major: u32, today: Date) -> bool {
    // ponytail: Feb 29 + 12 months is Feb 28; the next year is never a leap year
    let day = if (removed_on.month, removed_on.day) == (2, 29) {
        28
    } else {
        removed_on.day
    };
    let year_later = (removed_on.year + 1, removed_on.month, day);
    let months = (today.year, today.month, today.day) >= year_later;
    let majors = major(removed_in).is_ok_and(|m| current_major.saturating_sub(m) >= 2);
    months && majors
}

/// Re-adds every ledger entry to `ir` marked [`Deprecated`]: entities first, then fields (a field removed before its
/// entity goes into the entity's stored definition). Fields go after the current ones (D100: no `keep_position`).
pub fn apply(ir: &mut Ir, ledger: &Ledger) -> Result<(), String> {
    for e in &ledger.removed_entity {
        add_entity(ir, e)?;
    }
    for e in &ledger.removed_field {
        add_field(ir, e).map_err(|m| format!("{}: {m}", e.label()))?;
    }
    Ok(())
}

/// `ir` has a type, method, union or enum named `name`.
pub fn has_entity(ir: &Ir, name: &str) -> bool {
    ir.types.iter().any(|t| t.name == name)
        || ir.methods.iter().any(|m| m.name == name)
        || ir.unions.iter().any(|u| u.name == name)
        || ir.enums.iter().any(|x| x.name == name)
}

fn add_entity(ir: &mut Ir, e: &RemovedEntity) -> Result<(), String> {
    let name = e.entity.as_str();
    if has_entity(ir, name) {
        return Err(format!(
            "`{name}` is in the IR again; delete the entry (R28)"
        ));
    }
    let deprecated = Some(e.deprecated());
    match e.definition.clone() {
        EntityDef::Type(t) => ir.types.push(ir::Type { deprecated, ..t }),
        EntityDef::Method(m) => ir.methods.push(ir::Method { deprecated, ..m }),
        EntityDef::Union(u) => ir.unions.push(ir::Union { deprecated, ..u }),
        EntityDef::Enum(x) => ir.enums.push(ir::Enum { deprecated, ..x }),
    }
    Ok(())
}

fn add_field(ir: &mut Ir, e: &RemovedField) -> Result<(), String> {
    let deprecated = Some(e.deprecated());
    let again = || format!("`{}` is in the IR again; delete the entry (R28)", e.label());
    match e.definition.clone() {
        FieldDef::Field(f) => {
            let ty = ir.types.iter_mut().find(|t| t.name == e.entity);
            let ty = ty.ok_or_else(|| format!("no type `{}`", e.entity))?;
            if ty.fields.iter().any(|x| x.name == e.field) {
                return Err(again());
            }
            ty.fields.push(ir::Field { deprecated, ..f });
        }
        FieldDef::Param(p) => {
            let method = ir.methods.iter_mut().find(|m| m.name == e.entity);
            let method = method.ok_or_else(|| format!("no method `{}`", e.entity))?;
            if method.params.iter().any(|x| x.name == e.field) {
                return Err(again());
            }
            method.params.push(ir::Param { deprecated, ..p });
        }
    }
    Ok(())
}

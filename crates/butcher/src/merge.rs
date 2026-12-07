//! `butcher build`: the per-adapter IRs -> the merged `ir.json` (plan C-08, v4/research/02 §2, D118, R24).
//!
//! **Same API version** ([`merge`]): the OpenAPI schema is primary, the HTML is a structure check. Every fact both
//! sides state is compared; a [`Disagreement`] is
//! - [`Class::Structural`]: entity / field / param / usage presence, requiredness per direction, type shape, union
//!   members (set and order), constants, direction. It fails the build until a `[resolve]` pin in
//!   `heuristics.toml` names the side to keep; a schema fact never wins silently (R24);
//! - [`Class::Heuristic`]: the same, on an HTML fact a heuristic rule inferred; the report carries the rule id;
//! - [`Class::Doc`]: a doc one side leaves empty. A warning.
//!
//! The comparison only, not the merged IR, treats as equal: `Int` and `Int32` / `Int64`; the schema twin `InputX`
//! of an HTML `X` (C-09's D18 rule, see [`twins`]): HTML `X.request` is compared with `InputX`, `X.response` with
//! `X`; and two representation splits the schema makes where the HTML names one type:
//! - an inline union `X | V…` where the HTML has `X` and every `V` is a schema-only type whose fields are a subset
//!   of `X`'s (`Update.callback_query`);
//! - a schema union whose schema-only members together have the same fields as the HTML members (or the HTML
//!   type of that name) the schema lacks (`TransactionPartner`, `SuggestedPostPrice`).
//!
//! The merged IR keeps the HTML skeleton (entity, field and param order, docs, sections) and takes every fact from
//! the schema: widths, constraints, defaults, inline values, discriminators, bodies, error maps, and the schema's
//! representation of an equal split. Twin types stay as the schema has them (C-09 merges them). Schema-only
//! entities a pin or a split keeps are appended in schema order; a pinned fact gets
//! `Overlay { file: "heuristics.toml", key: "resolve.<path>" }`.
//!
//! **Versions differ or no schema** ([`html_only`]): the HTML decides and the header gets `html_only`. An entity
//! whose [`unchanged`] hash equals the previous snapshot's comes from the previous merged IR with the current docs;
//! a fact that differs from the current HTML one, or replaces a heuristic one, gets
//! `heuristic("merge.previous_snapshot")`. Building on its own output reproduces it byte for byte. A previous snapshot
//! that was merged is merged again from its committed `ir.html.json` + `ir.openapi.json` with the current pins first:
//! every disagreement of that cross-check must still be pinned (R24), and a changed pin reaches the reused facts.

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;
use serde_json::Value;

use crate::Error;
use crate::ir::{
    Direction, Fact, Field, Header, Ir, Method, Prim, Provenance, Source, Type, TypeRef, Union,
    Usage,
};
pub use crate::overlay::schema::Side;

/// `[resolve]` of `heuristics.toml`: disagreement path -> side.
pub type Pins = BTreeMap<String, Side>;

/// The overlay file that holds the `[resolve]` pins.
pub const PIN_FILE: &str = "heuristics.toml";
/// Provenance rule of a fact the html-only path takes from the previous snapshot.
pub const PREVIOUS_RULE: &str = "merge.previous_snapshot";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Class {
    Structural,
    Heuristic,
    Doc,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Disagreement {
    pub class: Class,
    /// `types.ChatPermissions.fields.can_send_messages.response.required`; the `[resolve]` key.
    pub path: String,
    /// The HTML rule id when the HTML fact is heuristic.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rule: Option<String>,
    /// Absent when the HTML lacks the item.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub html: Option<Value>,
    /// Absent when the schema lacks the item.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub openapi: Option<Value>,
    /// The pin that resolved it.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub resolved: Option<Side>,
}

/// `target/butcher/report.json`, written by every build (C-23, C-24 read it).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Report {
    pub api_version: String,
    pub html_only: bool,
    /// html-only: the version of the previous snapshot the gap fill used; absent: nothing was filled.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub previous: Option<String>,
    /// In IR order: types, unions, methods.
    pub disagreements: Vec<Disagreement>,
    /// `[resolve]` keys that match no disagreement of a cross-check that ran.
    pub stale_pins: Vec<String>,
    /// `path: Name` for every reference of the merged IR to an entity it lacks.
    pub dangling: Vec<String>,
}

impl Report {
    fn new(api_version: &str, html_only: bool) -> Report {
        Report {
            api_version: api_version.to_owned(),
            html_only,
            previous: None,
            disagreements: Vec::new(),
            stale_pins: Vec::new(),
            dangling: Vec::new(),
        }
    }

    /// An unresolved structural or heuristic disagreement, a stale pin or a dangling reference.
    pub fn failed(&self) -> bool {
        !self.stale_pins.is_empty()
            || !self.dangling.is_empty()
            || self
                .disagreements
                .iter()
                .any(|d| d.class != Class::Doc && d.resolved.is_none())
    }

    /// 2-space indented JSON with a trailing newline.
    pub fn to_json(&self) -> Result<String, Error> {
        let mut text =
            serde_json::to_string_pretty(self).map_err(|e| Error::Encode(e.to_string()))?;
        text.push('\n');
        Ok(text)
    }
}

/// The schema's request twins: `InputX` -> `X` for every schema type or union `InputX` the HTML lacks while both
/// have `X` (D18; C-09 reuses it).
pub fn twins(openapi: &Ir, html: &Ir) -> BTreeMap<String, String> {
    let (h, o) = (names(html), names(openapi));
    o.iter()
        .filter_map(|n| {
            let x = n.strip_prefix("Input")?;
            let twin = h.contains(x) && o.contains(x) && !h.contains(n);
            twin.then(|| ((*n).to_owned(), x.to_owned()))
        })
        .collect()
}

/// Compares the two IRs of one API version; the report has no `dangling` (that is a property of the merge).
pub fn cross_check(html: &Ir, openapi: &Ir, pins: &Pins) -> Report {
    Cx::new(html, openapi, pins).run(None).1
}

/// The equal-version merge. `Err` carries the report of a failed build.
pub fn merge(
    html: &Ir,
    openapi: &Ir,
    errors: Option<&Ir>,
    pins: &Pins,
) -> Result<(Ir, Report), Box<Report>> {
    let (ir, mut report) = Cx::new(html, openapi, pins).run(errors);
    report.dangling = dangling(&ir);
    if report.failed() {
        Err(Box::new(report))
    } else {
        Ok((ir, report))
    }
}

/// The previous snapshot, as `build` reads it from `butcher/snapshots/<version>/`.
#[derive(Debug, Clone)]
pub struct Previous {
    pub html: Ir,
    /// `ir.openapi.json`; written only by an equal-version build.
    pub openapi: Option<Ir>,
    /// `ir.json`
    pub merged: Ir,
}

/// The html-only build. `Err` carries the report of a failed build.
pub fn html_only(
    html: &Ir,
    errors: Option<&Ir>,
    previous: Option<&Previous>,
    pins: &Pins,
) -> Result<(Ir, Report), Box<Report>> {
    let mut ir = html.clone();
    ir.header = header(html, errors, true);
    ir.errors = errors.map(|e| e.errors.clone()).unwrap_or_default();
    let mut report = Report::new(&html.header.api_version, true);
    if let Some(prev) = previous {
        report.previous = Some(prev.merged.header.api_version.clone());
        // R24: a merged previous snapshot is merged again from its committed per-adapter IRs with the current
        // pins, so its findings must stay pinned and a changed pin reaches the reused facts. An html-only
        // snapshot ran no cross-check.
        let remerged = match (prev.merged.header.html_only, &prev.openapi) {
            (false, Some(openapi)) => {
                let (merged, check) = Cx::new(&prev.html, openapi, pins).run(None);
                let open = check
                    .disagreements
                    .into_iter()
                    .filter(|d| d.class != Class::Doc);
                report.disagreements = open.collect();
                report.stale_pins = check.stale_pins;
                Some(Previous {
                    html: prev.html.clone(),
                    openapi: None,
                    merged,
                })
            }
            _ => None,
        };
        fill(&mut ir, html, remerged.as_ref().unwrap_or(prev));
    }
    report.dangling = dangling(&ir);
    if report.failed() {
        Err(Box::new(report))
    } else {
        Ok((ir, report))
    }
}

fn header(html: &Ir, errors: Option<&Ir>, html_only: bool) -> Header {
    let mut sources = vec![Source::Html];
    if !html_only {
        sources.push(Source::Openapi);
    }
    if errors.is_some() {
        sources.push(Source::Errors);
    }
    Header {
        api_version: html.header.api_version.clone(),
        api_date: html.header.api_date.clone(),
        sources,
        html_only,
        preview: html.header.preview,
    }
}

// ---------------------------------------------------------------------------------------------------------------
// lookups and references

fn names(ir: &Ir) -> BTreeSet<&str> {
    let types = ir.types.iter().map(|t| t.name.as_str());
    types
        .chain(ir.unions.iter().map(|u| u.name.as_str()))
        .collect()
}

fn find_ty<'a>(ir: &'a Ir, name: &str) -> Option<&'a Type> {
    ir.types.iter().find(|t| t.name == name)
}

fn find_union<'a>(ir: &'a Ir, name: &str) -> Option<&'a Union> {
    ir.unions.iter().find(|u| u.name == name)
}

fn find_method<'a>(ir: &'a Ir, name: &str) -> Option<&'a Method> {
    ir.methods.iter().find(|m| m.name == name)
}

fn find_field<'a>(ty: &'a Type, name: &str) -> Option<&'a Field> {
    ty.fields.iter().find(|f| f.name == name)
}

fn field_names(ir: &Ir, ty: &str) -> BTreeSet<String> {
    find_ty(ir, ty)
        .map(|t| t.fields.iter().map(|f| f.name.clone()).collect())
        .unwrap_or_default()
}

fn ref_name(ty: &TypeRef) -> Option<&str> {
    match ty {
        TypeRef::Ref(name) => Some(name),
        _ => None,
    }
}

fn refs(ty: &TypeRef, out: &mut Vec<String>) {
    match ty {
        TypeRef::Prim(_) => {}
        TypeRef::Ref(name) => out.push(name.clone()),
        TypeRef::Array(inner) => refs(inner, out),
        TypeRef::Union(items) => items.iter().for_each(|i| refs(i, out)),
    }
}

/// Every reference of an entity with the path it sits at; keys are `types.X`, `unions.U`, `methods.m`.
fn entity_refs(ir: &Ir) -> Vec<(String, Vec<(String, String)>)> {
    let mut out = Vec::new();
    let one = |at: String, ty: &TypeRef| {
        let mut names = Vec::new();
        refs(ty, &mut names);
        names.into_iter().map(move |n| (at.clone(), n))
    };
    for t in &ir.types {
        let base = format!("types.{}", t.name);
        let r = t
            .fields
            .iter()
            .flat_map(|f| one(format!("{base}.fields.{}", f.name), &f.ty.value));
        out.push((base.clone(), r.collect()));
    }
    for u in &ir.unions {
        let base = format!("unions.{}", u.name);
        let members = u
            .members
            .value
            .iter()
            .map(|m| (format!("{base}.members"), m.clone()));
        let mut r: Vec<_> = members.collect();
        r.extend(u.other.iter().flat_map(|o| one(format!("{base}.other"), o)));
        if let Some(d) = &u.discriminator {
            let at = format!("{base}.discriminator");
            r.extend(d.value.mapping.values().map(|m| (at.clone(), m.clone())));
        }
        out.push((base, r));
    }
    for m in &ir.methods {
        let base = format!("methods.{}", m.name);
        let mut r: Vec<_> = m
            .params
            .iter()
            .flat_map(|p| one(format!("{base}.params.{}", p.name), &p.ty.value))
            .collect();
        r.extend(one(format!("{base}.returns"), &m.returns.value));
        out.push((base, r));
    }
    out
}

/// `path: Name` for every reference to a type, union or enum the IR lacks, in IR order.
pub fn dangling(ir: &Ir) -> Vec<String> {
    let mut known = names(ir);
    known.extend(ir.enums.iter().map(|e| e.name.as_str()));
    let mut out = Vec::new();
    for (_, r) in entity_refs(ir) {
        for (at, name) in r {
            let line = format!("{at}: {name}");
            if !known.contains(name.as_str()) && !out.contains(&line) {
                out.push(line);
            }
        }
    }
    out
}

// ---------------------------------------------------------------------------------------------------------------
// the equal-version comparison and merge

fn pinned(path: &str) -> Provenance {
    Provenance::Overlay {
        file: PIN_FILE.to_owned(),
        key: format!("resolve.{path}"),
    }
}

fn json<T: Serialize>(value: &T) -> Value {
    serde_json::to_value(value).unwrap_or(Value::Null)
}

fn usage_of(field: &Field, d: Direction) -> Option<&Usage> {
    match d {
        Direction::Request => field.request.as_ref(),
        _ => field.response.as_ref(),
    }
}

fn set_usage(field: &mut Field, d: Direction, usage: Option<Usage>) {
    match d {
        Direction::Request => field.request = usage,
        _ => field.response = usage,
    }
}

/// A field of `field`'s name and type with no usage, for a usage a pin adds to a side that lacks the field.
fn skeleton(field: &Field, path: &str) -> Field {
    let mut out = field.clone();
    out.ty.by = pinned(path);
    out.request = None;
    out.response = None;
    out
}

/// The direction of a type and its twin together.
fn combine(a: Direction, b: Direction) -> Direction {
    if a == b { a } else { Direction::Both }
}

struct Cx<'a> {
    html: &'a Ir,
    oa: &'a Ir,
    pins: &'a Pins,
    html_names: BTreeSet<&'a str>,
    /// `X` -> `InputX`
    twin_of: BTreeMap<String, String>,
    /// `InputX` -> `X`: the name a twin stands for in a comparison
    base: BTreeMap<String, String>,
    /// inline variant `V` -> the HTML types `X` it stands for inside a union that also holds `X`
    variants: BTreeMap<String, BTreeSet<String>>,
    /// schema-only types a twin or a split explains; never reported as missing from the HTML
    explained: BTreeSet<String>,
    /// HTML types a schema union re-split replaces (dropped from the merged IR)
    split_away: BTreeSet<String>,
    /// HTML type `X` the schema models as a union `X` with the same fields
    kind_split: BTreeSet<String>,
    /// union -> (HTML-only members, schema-only members) of an equal re-split
    union_split: BTreeMap<String, (Vec<String>, Vec<String>)>,
    report: Vec<Disagreement>,
}

impl<'a> Cx<'a> {
    fn new(html: &'a Ir, oa: &'a Ir, pins: &'a Pins) -> Cx<'a> {
        let twins = twins(oa, html);
        let mut cx = Cx {
            html,
            oa,
            pins,
            html_names: names(html),
            twin_of: twins.iter().map(|(i, x)| (x.clone(), i.clone())).collect(),
            explained: twins.keys().cloned().collect(),
            base: twins,
            variants: BTreeMap::new(),
            split_away: BTreeSet::new(),
            kind_split: BTreeSet::new(),
            union_split: BTreeMap::new(),
            report: Vec::new(),
        };
        cx.inline_variants();
        cx.union_splits();
        cx
    }

    /// A schema-only type the HTML lacks and no twin explains.
    fn schema_only(&self, name: &str) -> bool {
        !self.html_names.contains(name) && !self.base.contains_key(name)
    }

    fn inline_variants(&mut self) {
        let oa = self.oa;
        let mut all = Vec::new();
        for t in &oa.types {
            all.extend(t.fields.iter().map(|f| &f.ty.value));
        }
        for m in &oa.methods {
            all.extend(m.params.iter().map(|p| &p.ty.value));
            all.push(&m.returns.value);
        }
        // to a fixpoint: a variant's field may name another variant found later
        loop {
            let before = self.variants.clone();
            let mut stack = all.clone();
            while let Some(ty) = stack.pop() {
                match ty {
                    TypeRef::Array(inner) => stack.push(inner),
                    TypeRef::Union(items) => {
                        stack.extend(items);
                        self.inline_union(items);
                    }
                    _ => {}
                }
            }
            if self.variants == before {
                break;
            }
        }
    }

    fn inline_union(&mut self, items: &[TypeRef]) {
        let named: Vec<&str> = items.iter().filter_map(ref_name).collect();
        let (html, oa) = (self.html, self.oa);
        for (x, xt) in named.iter().filter_map(|x| Some((x, find_ty(html, x)?))) {
            for (v, vt) in named.iter().filter_map(|v| Some((v, find_ty(oa, v)?))) {
                if self.schema_only(v) && self.fits(vt, &[xt]) {
                    let x = (*x).to_owned();
                    self.variants.entry((*v).to_owned()).or_default().insert(x);
                    self.explained.insert((*v).to_owned());
                }
            }
        }
    }

    /// Every field of the schema variant `v` is a field of one of the HTML types `xs`, with the same type.
    fn fits(&self, v: &Type, xs: &[&Type]) -> bool {
        v.fields.iter().all(|f| {
            let same = |x: &&Type| {
                find_field(x, &f.name).is_some_and(|h| self.same_ty(&f.ty.value, &h.ty.value))
            };
            xs.iter().any(same)
        })
    }

    /// A schema field type equals an HTML one; a bare variant ref equals each HTML type it is a variant of.
    fn same_ty(&self, schema: &TypeRef, html: &TypeRef) -> bool {
        match (schema, html) {
            (TypeRef::Ref(v), TypeRef::Ref(x))
                if self.variants.get(v).is_some_and(|xs| xs.contains(x)) =>
            {
                true
            }
            (TypeRef::Array(a), TypeRef::Array(b)) => self.same_ty(a, b),
            _ => self.norm(schema) == self.norm(html),
        }
    }

    /// The HTML type a variant stands for among `names`, if it is a variant of one of them.
    fn fold<'n>(&self, v: &str, names: impl Iterator<Item = &'n str> + Clone) -> Option<String> {
        let xs = self.variants.get(v)?;
        names.clone().find(|n| xs.contains(*n)).map(str::to_owned)
    }

    fn union_splits(&mut self) {
        let oa_names = names(self.oa);
        for u in &self.oa.unions {
            let (html_members, is_type) = match find_union(self.html, &u.name) {
                Some(h) => (h.members.value.clone(), false),
                None if find_ty(self.html, &u.name).is_some() => (vec![u.name.clone()], true),
                None => continue,
            };
            let a: Vec<String> = html_members
                .into_iter()
                .filter(|m| is_type || !oa_names.contains(m.as_str()))
                .collect();
            let b: Vec<String> = u
                .members
                .value
                .iter()
                .filter(|m| self.schema_only(m) && !self.variants.contains_key(*m))
                .cloned()
                .collect();
            let fa: BTreeSet<String> = a.iter().flat_map(|m| field_names(self.html, m)).collect();
            let fb: BTreeSet<String> = b.iter().flat_map(|m| field_names(self.oa, m)).collect();
            let xs: Vec<&Type> = a.iter().filter_map(|m| find_ty(self.html, m)).collect();
            let fit = b
                .iter()
                .filter_map(|m| find_ty(self.oa, m))
                .all(|v| self.fits(v, &xs));
            if a.is_empty() || b.is_empty() || fa != fb || !fit {
                continue;
            }
            self.explained.extend(b.iter().cloned());
            if is_type {
                self.kind_split.insert(u.name.clone());
            } else {
                self.split_away.extend(a.iter().cloned());
                self.union_split.insert(u.name.clone(), (a, b));
            }
        }
    }

    /// The comparison form of a type: widths dropped, twins (and inline variants next to their type) named by their
    /// HTML type, union members
    /// deduplicated (first wins), a one-member union unwrapped.
    fn norm(&self, ty: &TypeRef) -> TypeRef {
        match ty {
            TypeRef::Prim(Prim::Int32 | Prim::Int64) => TypeRef::Prim(Prim::Int),
            TypeRef::Prim(p) => TypeRef::Prim(*p),
            TypeRef::Ref(n) => TypeRef::Ref(self.base.get(n).unwrap_or(n).clone()),
            TypeRef::Array(inner) => TypeRef::Array(Box::new(self.norm(inner))),
            TypeRef::Union(items) => {
                // an inline variant stands for its HTML type only next to it
                let held = items.iter().filter_map(ref_name);
                let variant = |i: &TypeRef| match i {
                    TypeRef::Ref(v) => self.fold(v, held.clone()).map(TypeRef::Ref),
                    _ => None,
                };
                let mut out: Vec<TypeRef> = Vec::new();
                for item in items
                    .iter()
                    .map(|i| variant(i).unwrap_or_else(|| self.norm(i)))
                {
                    if !out.contains(&item) {
                        out.push(item);
                    }
                }
                match <[TypeRef; 1]>::try_from(out) {
                    Ok([one]) => one,
                    Err(out) => TypeRef::Union(out),
                }
            }
        }
    }

    fn norm_names(&self, names: &[String], drop: &[String]) -> Vec<String> {
        let mut out: Vec<String> = Vec::new();
        let held = names.iter().map(String::as_str);
        for n in names.iter().filter(|n| !drop.contains(n)) {
            let n = self
                .fold(n, held.clone())
                .unwrap_or_else(|| self.base.get(n).unwrap_or(n).clone());
            if !out.contains(&n) {
                out.push(n);
            }
        }
        out
    }

    /// Records a disagreement; returns the pin that resolves it.
    fn note<H: Serialize, O: Serialize>(
        &mut self,
        path: String,
        by: Option<&Provenance>,
        html: Option<&H>,
        openapi: Option<&O>,
    ) -> Option<Side> {
        let rule = match by {
            Some(Provenance::Heuristic(rule)) => Some(rule.clone()),
            _ => None,
        };
        let class = if rule.is_some() {
            Class::Heuristic
        } else {
            Class::Structural
        };
        let resolved = self.pins.get(&path).copied();
        self.report.push(Disagreement {
            class,
            path,
            rule,
            html: html.map(json),
            openapi: openapi.map(json),
            resolved,
        });
        resolved
    }

    /// A presence disagreement: the item is a `html` on one side and an `openapi` (or nothing) on the other.
    fn presence(
        &mut self,
        path: String,
        html: Option<&str>,
        openapi: Option<&str>,
    ) -> Option<Side> {
        self.note(path, None, html.as_ref(), openapi.as_ref())
    }

    fn doc(&mut self, path: String, html: &str, openapi: &str) {
        if html.is_empty() == openapi.is_empty() {
            return;
        }
        let side = |d: &str| (!d.is_empty()).then(|| Value::String(d.to_owned()));
        // docs always come from the HTML: a pin on a doc path is stale
        self.report.push(Disagreement {
            class: Class::Doc,
            path,
            rule: None,
            html: side(html),
            openapi: side(openapi),
            resolved: None,
        });
    }

    /// The merged fact: the schema's when both agree, else the pinned side's.
    fn fact<T: Clone + Serialize>(
        &mut self,
        path: String,
        h: &Fact<T>,
        o: &Fact<T>,
        same: bool,
    ) -> Fact<T> {
        if same {
            return o.clone();
        }
        let pin = self.note(path.clone(), Some(&h.by), Some(&h.value), Some(&o.value));
        pick(&path, pin, h, o)
    }

    fn opt<T: Clone + PartialEq + Serialize>(
        &mut self,
        path: String,
        h: Option<&Fact<T>>,
        o: Option<&Fact<T>>,
    ) -> Option<Fact<T>> {
        match (h, o) {
            (Some(h), Some(o)) => Some(self.fact(path, h, o, h.value == o.value)),
            (None, None) => None,
            _ => {
                let by = h.map(|h| &h.by);
                let pin = self.note(path.clone(), by, h.map(|h| &h.value), o.map(|o| &o.value));
                let side = if pin == Some(Side::Html) { h } else { o };
                let value = side.map(|f| f.value.clone());
                match pin {
                    Some(_) => value.map(|value| Fact {
                        value,
                        by: pinned(&path),
                    }),
                    None => o.cloned(),
                }
            }
        }
    }

    fn usage(&mut self, path: &str, h: &Usage, o: &Usage) -> Usage {
        let mut out = o.clone();
        let same = h.required.value == o.required.value;
        out.required = self.fact(format!("{path}.required"), &h.required, &o.required, same);
        let at = format!("{path}.constant");
        out.constant = self.opt(at, h.constant.as_ref(), o.constant.as_ref());
        out
    }

    fn run(mut self, errors: Option<&Ir>) -> (Ir, Report) {
        let mut inputs = BTreeMap::new();
        let types = self.types(&mut inputs);
        let unions = self.unions();
        let methods = self.methods();
        let mut enums = self.html.enums.clone();
        // ponytail: neither adapter emits named enums today; schema-only ones are kept, nothing is compared
        let extra = self
            .oa
            .enums
            .iter()
            .filter(|e| !enums.iter().any(|h| h.name == e.name));
        let extra: Vec<_> = extra.cloned().collect();
        enums.extend(extra);
        let mut ir = Ir {
            header: header(self.html, errors, false),
            types,
            methods,
            enums,
            unions,
            errors: errors.map(|e| e.errors.clone()).unwrap_or_default(),
            shortcuts: Vec::new(),
            events: Vec::new(),
        };
        // an `html` pin can keep a reference to an HTML type or union a re-split replaced: bring it back
        loop {
            let missing: BTreeSet<String> = dangling_names(&ir).into_iter().collect();
            let wanted = |name: &String| self.split_away.contains(name) && missing.contains(name);
            let types: Vec<Type> = self
                .html
                .types
                .iter()
                .filter(|t| wanted(&t.name))
                .cloned()
                .collect();
            let unions: Vec<Union> = self
                .html
                .unions
                .iter()
                .filter(|u| wanted(&u.name))
                .cloned()
                .collect();
            if types.is_empty() && unions.is_empty() {
                break;
            }
            ir.types.extend(types);
            ir.unions.extend(unions);
        }
        let open = self.report.iter().filter(|d| d.class != Class::Doc);
        let used: BTreeSet<&str> = open.map(|d| d.path.as_str()).collect();
        let stale = self
            .pins
            .keys()
            .filter(|k| !used.contains(k.as_str()))
            .cloned()
            .collect();
        let mut report = Report::new(&self.html.header.api_version, false);
        report.disagreements = self.report;
        report.stale_pins = stale;
        (ir, report)
    }

    fn types(&mut self, inputs: &mut BTreeMap<String, Type>) -> Vec<Type> {
        let (html, oa) = (self.html, self.oa);
        let mut out = Vec::new();
        for h in &html.types {
            let path = format!("types.{}", h.name);
            if self.split_away.contains(&h.name) || self.kind_split.contains(&h.name) {
                // the schema's representation is emitted instead
                continue;
            }
            if let Some(o) = find_ty(oa, &h.name) {
                out.push(self.ty(h, o, inputs));
                continue;
            }
            let kind = find_union(oa, &h.name).map(|_| "union");
            if self.presence(path.clone(), Some("type"), kind) == Some(Side::Html) {
                let mut t = h.clone();
                t.direction.by = pinned(&path);
                out.push(t);
            }
        }
        for o in oa.types.iter().filter(|o| find_ty(html, &o.name).is_none()) {
            if let Some(t) = inputs.remove(&o.name) {
                out.push(t);
            } else if self.explained.contains(&o.name) {
                out.push(o.clone());
            } else if find_union(html, &o.name).is_some() {
                // reported by `unions()` under `unions.<name>`
                if self.pins.get(&format!("unions.{}", o.name)) == Some(&Side::Openapi) {
                    out.push(o.clone());
                }
            } else if self.presence(format!("types.{}", o.name), None, Some("type"))
                == Some(Side::Openapi)
            {
                out.push(o.clone());
            }
        }
        out
    }

    fn ty(&mut self, h: &Type, o: &Type, inputs: &mut BTreeMap<String, Type>) -> Type {
        let oa = self.oa;
        let base = format!("types.{}", h.name);
        let input = self.twin_of.get(&h.name).and_then(|n| find_ty(oa, n));
        self.doc(format!("{base}.doc"), &h.doc, &o.doc);
        let mut merged = o.clone();
        merged.doc = h.doc.clone();
        merged.section = h.section.clone();
        merged.fields = Vec::new();

        let dir = input.map_or(o.direction.value, |i| {
            combine(o.direction.value, i.direction.value)
        });
        if h.direction.value != dir {
            let path = format!("{base}.direction");
            let pin = self.note(
                path.clone(),
                Some(&h.direction.by),
                Some(&h.direction.value),
                Some(&dir),
            );
            merged.direction = pick(&path, pin, &h.direction, &o.direction);
        }

        let mut order: Vec<&str> = h.fields.iter().map(|f| f.name.as_str()).collect();
        let rest = o.fields.iter().chain(input.iter().flat_map(|i| &i.fields));
        for f in rest {
            if !order.contains(&f.name.as_str()) {
                order.push(&f.name);
            }
        }
        let mut input_m = input.map(|i| inputs.entry(i.name.clone()).or_insert_with(|| i.clone()));
        for name in order {
            let path = format!("{base}.fields.{name}");
            let hf = find_field(h, name);
            let of = find_field(o, name);
            let inf = input.and_then(|i| find_field(i, name));
            let Some(hf) = hf else {
                if self.presence(path, None, Some("field")) == Some(Side::Html) {
                    if let Some(im) = input_m.as_deref_mut() {
                        im.fields.retain(|f| f.name != name);
                    }
                } else {
                    merged.fields.extend(of.cloned());
                }
                continue;
            };
            if of.is_none() && inf.is_none() {
                if self.presence(path.clone(), Some("field"), None) == Some(Side::Html) {
                    let mut f = hf.clone();
                    f.ty.by = pinned(&path);
                    // a twin keeps the request side on `InputX`
                    if let Some(im) = input_m.as_deref_mut() {
                        if f.request.is_some() {
                            im.fields.push(Field {
                                response: None,
                                ..f.clone()
                            });
                        }
                        f.request = None;
                    }
                    if f.request.is_some() || f.response.is_some() {
                        merged.fields.push(f);
                    }
                }
                continue;
            }
            let field = self.field(&path, hf, of, inf, input_m.as_deref_mut());
            merged.fields.extend(field);
        }
        merged
    }

    /// One field both sides have (in `X` or, for a twin, in `InputX`); returns the merged `X` field.
    fn field(
        &mut self,
        path: &str,
        hf: &Field,
        of: Option<&Field>,
        inf: Option<&Field>,
        mut input: Option<&mut Type>,
    ) -> Option<Field> {
        let doc = of.or(inf).map_or("", |f| f.doc.as_str());
        self.doc(format!("{path}.doc"), &hf.doc, doc);
        let mut mx = of.cloned();
        // a twin side's type is compared only where the HTML has that usage: a missing usage is one presence
        // disagreement, not two
        let twin = input.is_some();
        if let Some(m) = mx.as_mut() {
            m.doc = hf.doc.clone();
        }
        if let (Some(m), Some(of), true) = (mx.as_mut(), of, !twin || hf.response.is_some()) {
            let same = self.norm(&hf.ty.value) == self.norm(&of.ty.value);
            m.ty = self.fact(format!("{path}.type"), &hf.ty, &of.ty, same);
        }
        if let (Some(im), Some(inf), true) = (input.as_deref_mut(), inf, hf.request.is_some()) {
            let same = self.norm(&hf.ty.value) == self.norm(&inf.ty.value);
            let ty = self.fact(format!("{path}.request.type"), &hf.ty, &inf.ty, same);
            if let Some(f) = im.fields.iter_mut().find(|f| f.name == hf.name) {
                f.ty = ty;
            }
        }
        for d in [Direction::Request, Direction::Response] {
            let label = if d == Direction::Request {
                "request"
            } else {
                "response"
            };
            let upath = format!("{path}.{label}");
            let on_input = d == Direction::Request && input.is_some();
            let src = if on_input { inf } else { of };
            let hu = usage_of(hf, d);
            let ou = src.and_then(|s| usage_of(s, d));
            let new = match (hu, ou) {
                (None, None) => continue,
                (Some(hu), Some(ou)) => self.usage(&upath, hu, ou),
                _ => {
                    let present = |u: Option<&Usage>| u.map(|_| "usage");
                    if self.presence(upath.clone(), present(hu), present(ou)) != Some(Side::Html) {
                        continue;
                    }
                    let Some(hu) = hu else {
                        // the HTML lacks the usage: drop the schema's, and the field once it has none
                        let unused = |f: &Field| f.request.is_none() && f.response.is_none();
                        match (on_input, input.as_deref_mut()) {
                            (true, Some(im)) => {
                                im.fields
                                    .iter_mut()
                                    .filter(|f| f.name == hf.name)
                                    .for_each(|f| set_usage(f, d, None));
                                im.fields.retain(|f| !unused(f));
                            }
                            _ => {
                                mx.iter_mut().for_each(|f| set_usage(f, d, None));
                                mx = mx.filter(|f| !unused(f));
                            }
                        }
                        continue;
                    };
                    let mut u = hu.clone();
                    u.required.by = pinned(&upath);
                    u
                }
            };
            let target = match (on_input, input.as_deref_mut()) {
                (true, Some(im)) => {
                    let at = im.fields.iter().position(|f| f.name == hf.name);
                    let at = at.unwrap_or_else(|| {
                        im.fields.push(skeleton(hf, &upath));
                        im.fields.len() - 1
                    });
                    &mut im.fields[at]
                }
                _ => mx.get_or_insert_with(|| skeleton(hf, &upath)),
            };
            set_usage(target, d, Some(new));
        }
        mx
    }

    fn unions(&mut self) -> Vec<Union> {
        let (html, oa) = (self.html, self.oa);
        let mut inputs: BTreeMap<String, Union> = BTreeMap::new();
        let mut out = Vec::new();
        let away = self.split_away.clone();
        for h in html.unions.iter().filter(|u| !away.contains(&u.name)) {
            let path = format!("unions.{}", h.name);
            let Some(o) = find_union(oa, &h.name) else {
                let kind = find_ty(oa, &h.name).map(|_| "type");
                if self.presence(path.clone(), Some("union"), kind) == Some(Side::Html) {
                    let mut u = h.clone();
                    u.members.by = pinned(&path);
                    out.push(u);
                }
                continue;
            };
            self.doc(format!("{path}.doc"), &h.doc, &o.doc);
            let mut m = o.clone();
            m.doc = h.doc.clone();
            m.section = h.section.clone();
            let (a, b) = self.union_split.get(&h.name).cloned().unwrap_or_default();
            let hn = self.norm_names(&h.members.value, &a);
            let on = self.norm_names(&o.members.value, &b);
            if hn != on {
                let at = format!("{path}.members");
                let pin = self.note(at.clone(), Some(&h.members.by), Some(&hn), Some(&on));
                m.members = pick(&at, pin, &h.members, &o.members);
                // the discriminator only maps the members kept
                let members = &m.members.value;
                if let Some(d) = m.discriminator.as_mut() {
                    d.value.mapping.retain(|_, t| members.contains(t));
                }
                // none of the kept members mapped: the HTML's own discriminator, if any
                m.discriminator = m
                    .discriminator
                    .take()
                    .filter(|d| !d.value.mapping.is_empty())
                    .or_else(|| h.discriminator.clone());
            }
            let ho: Vec<TypeRef> = h.other.iter().map(|t| self.norm(t)).collect();
            let oo: Vec<TypeRef> = o.other.iter().map(|t| self.norm(t)).collect();
            if ho != oo {
                let at = format!("{path}.other");
                if self.note(at, None, Some(&ho), Some(&oo)) == Some(Side::Html) {
                    m.other = h.other.clone();
                }
            }
            if let Some(i) = self.twin_of.get(&h.name).and_then(|n| find_union(oa, n)) {
                let inn = self.norm_names(&i.members.value, &[]);
                let mut mi = i.clone();
                if hn != inn {
                    let at = format!("{path}.request.members");
                    let pin = self.note(at.clone(), Some(&h.members.by), Some(&hn), Some(&inn));
                    // the HTML members, each by its request twin where the schema has one
                    let mut twin_names = h.clone();
                    twin_names.members.value = h
                        .members
                        .value
                        .iter()
                        .map(|n| self.twin_of.get(n).unwrap_or(n).clone())
                        .collect();
                    mi.members = pick(&at, pin, &twin_names.members, &i.members);
                }
                inputs.insert(i.name.clone(), mi);
            }
            out.push(m);
        }
        for o in oa
            .unions
            .iter()
            .filter(|o| find_union(html, &o.name).is_none())
        {
            if let Some(h) = find_ty(html, &o.name) {
                // an HTML type: equal by split, or reported by `types()` under `types.<name>`
                let pin = self.pins.get(&format!("types.{}", o.name));
                if self.kind_split.contains(&o.name) || pin == Some(&Side::Openapi) {
                    let mut u = o.clone();
                    u.doc = h.doc.clone();
                    u.section = h.section.clone();
                    out.push(u);
                }
            } else if let Some(u) = inputs.remove(&o.name) {
                out.push(u);
            } else if self.explained.contains(&o.name)
                || self.presence(format!("unions.{}", o.name), None, Some("union"))
                    == Some(Side::Openapi)
            {
                out.push(o.clone());
            }
        }
        out
    }

    fn methods(&mut self) -> Vec<Method> {
        let (html, oa) = (self.html, self.oa);
        let mut out = Vec::new();
        for h in &html.methods {
            let base = format!("methods.{}", h.name);
            let Some(o) = find_method(oa, &h.name) else {
                if self.presence(base.clone(), Some("method"), None) == Some(Side::Html) {
                    let mut m = h.clone();
                    m.returns.by = pinned(&base);
                    out.push(m);
                }
                continue;
            };
            self.doc(format!("{base}.doc"), &h.doc, &o.doc);
            let mut m = o.clone();
            m.doc = h.doc.clone();
            m.section = h.section.clone();
            m.params = Vec::new();
            let mut order: Vec<&str> = h.params.iter().map(|p| p.name.as_str()).collect();
            for p in &o.params {
                if !order.contains(&p.name.as_str()) {
                    order.push(&p.name);
                }
            }
            for name in order {
                let path = format!("{base}.params.{name}");
                let hp = h.params.iter().find(|p| p.name == name);
                let op = o.params.iter().find(|p| p.name == name);
                match (hp, op) {
                    (Some(hp), Some(op)) => {
                        self.doc(format!("{path}.doc"), &hp.doc, &op.doc);
                        let mut p = op.clone();
                        p.doc = hp.doc.clone();
                        let same = self.norm(&hp.ty.value) == self.norm(&op.ty.value);
                        p.ty = self.fact(format!("{path}.type"), &hp.ty, &op.ty, same);
                        let same = hp.required.value == op.required.value;
                        let at = format!("{path}.required");
                        p.required = self.fact(at, &hp.required, &op.required, same);
                        let at = format!("{path}.constant");
                        p.constant = self.opt(at, hp.constant.as_ref(), op.constant.as_ref());
                        m.params.push(p);
                    }
                    (Some(hp), None) => {
                        if self.presence(path.clone(), Some("param"), None) == Some(Side::Html) {
                            let mut p = hp.clone();
                            p.ty.by = pinned(&path);
                            m.params.push(p);
                        }
                    }
                    (None, op) => {
                        if self.presence(path, None, Some("param")) != Some(Side::Html) {
                            m.params.extend(op.cloned());
                        }
                    }
                }
            }
            let same = self.norm(&h.returns.value) == self.norm(&o.returns.value);
            m.returns = self.fact(format!("{base}.returns"), &h.returns, &o.returns, same);
            out.push(m);
        }
        for o in oa
            .methods
            .iter()
            .filter(|o| find_method(html, &o.name).is_none())
        {
            let path = format!("methods.{}", o.name);
            if self.presence(path, None, Some("method")) == Some(Side::Openapi) {
                out.push(o.clone());
            }
        }
        out
    }
}

fn pick<T: Clone>(path: &str, pin: Option<Side>, h: &Fact<T>, o: &Fact<T>) -> Fact<T> {
    match pin {
        None => o.clone(),
        Some(side) => Fact {
            value: if side == Side::Html {
                h.value.clone()
            } else {
                o.value.clone()
            },
            by: pinned(path),
        },
    }
}

// ---------------------------------------------------------------------------------------------------------------
// the html-only path

/// Keys (`types.X`, `unions.U`, `methods.m`) of the entities whose hash is equal in both HTML IRs. The hash covers
/// the entity's node and the transitive closure of the types, unions and enums it references, docs and sections
/// stripped: a change in a referenced type changes the referencing entity (R24).
pub fn unchanged(current_html: &Ir, previous_html: &Ir) -> BTreeSet<String> {
    let now = hashes(current_html);
    let before = hashes(previous_html);
    now.into_iter()
        .filter(|(k, h)| before.get(k) == Some(h))
        .map(|(k, _)| k)
        .collect()
}

/// entity key -> sha256 over the sorted `(key, node digest)` pairs of its closure.
fn hashes(ir: &Ir) -> BTreeMap<String, String> {
    let mut node: BTreeMap<String, String> = BTreeMap::new();
    for t in &ir.types {
        let mut t = t.clone();
        t.doc.clear();
        t.section = None;
        t.fields.iter_mut().for_each(|f| f.doc.clear());
        node.insert(format!("types.{}", t.name), digest(&t));
    }
    for u in &ir.unions {
        let mut u = u.clone();
        u.doc.clear();
        u.section = None;
        node.insert(format!("unions.{}", u.name), digest(&u));
    }
    for e in &ir.enums {
        let mut e = e.clone();
        e.doc.clear();
        node.insert(format!("enums.{}", e.name), digest(&e));
    }
    for m in &ir.methods {
        let mut m = m.clone();
        m.doc.clear();
        m.section = None;
        m.params.iter_mut().for_each(|p| p.doc.clear());
        node.insert(format!("methods.{}", m.name), digest(&m));
    }
    // a referenced name is a type, a union or an enum
    let key_of = |name: &str| {
        ["types", "unions", "enums"]
            .iter()
            .map(|k| format!("{k}.{name}"))
            .find(|k| node.contains_key(k))
    };
    let edges: BTreeMap<String, Vec<String>> = entity_refs(ir)
        .into_iter()
        .map(|(k, r)| (k, r.into_iter().filter_map(|(_, n)| key_of(&n)).collect()))
        .collect();
    let mut out = BTreeMap::new();
    for key in node.keys() {
        let mut seen = BTreeSet::from([key.clone()]);
        let mut stack = vec![key.clone()];
        while let Some(k) = stack.pop() {
            for next in edges.get(&k).into_iter().flatten() {
                if seen.insert(next.clone()) {
                    stack.push(next.clone());
                }
            }
        }
        let mut text = String::new();
        for k in &seen {
            let d = node.get(k).map_or("", String::as_str);
            text.push_str(&format!("{k}\0{d}\0"));
        }
        out.insert(key.clone(), crate::fetch::sha256(text.as_bytes()));
    }
    out
}

/// sha256 of a node's compact JSON (struct keys in declaration order, maps sorted).
fn digest<T: Serialize>(node: &T) -> String {
    crate::fetch::sha256(serde_json::to_string(node).unwrap_or_default().as_bytes())
}

/// A fact of an unchanged entity: the previous one, relabelled unless the current HTML states the same.
fn keep<T: Clone + PartialEq>(prev: &Fact<T>, cur: Option<&Fact<T>>) -> Fact<T> {
    match cur {
        Some(c) if c == prev => c.clone(),
        Some(c) if c.value == prev.value && !matches!(c.by, Provenance::Heuristic(_)) => c.clone(),
        _ => Fact {
            value: prev.value.clone(),
            by: Provenance::Heuristic(PREVIOUS_RULE.to_owned()),
        },
    }
}

fn keep_opt<T: Clone + PartialEq>(
    prev: Option<&Fact<T>>,
    cur: Option<&Fact<T>>,
) -> Option<Fact<T>> {
    prev.map(|p| keep(p, cur))
}

fn keep_constraints<T: Clone + PartialEq>(prev: &[Fact<T>], cur: &[Fact<T>]) -> Vec<Fact<T>> {
    prev.iter()
        .map(|p| keep(p, cur.iter().find(|c| c.value == p.value)))
        .collect()
}

fn keep_usage(prev: &Usage, cur: Option<&Usage>) -> Usage {
    Usage {
        required: keep(&prev.required, cur.map(|c| &c.required)),
        constant: keep_opt(
            prev.constant.as_ref(),
            cur.and_then(|c| c.constant.as_ref()),
        ),
        default: keep_opt(prev.default.as_ref(), cur.and_then(|c| c.default.as_ref())),
    }
}

fn fill_type(prev: &Type, cur: Option<&Type>) -> Type {
    let mut out = prev.clone();
    if let Some(c) = cur {
        out.doc = c.doc.clone();
        out.section = c.section.clone();
    }
    out.direction = keep(&prev.direction, cur.map(|c| &c.direction));
    for f in &mut out.fields {
        let cf = cur.and_then(|c| find_field(c, &f.name));
        if let Some(cf) = cf {
            f.doc = cf.doc.clone();
        }
        f.ty = keep(&f.ty, cf.map(|c| &c.ty));
        f.values = keep_opt(f.values.as_ref(), cf.and_then(|c| c.values.as_ref()));
        f.constraints = keep_constraints(&f.constraints, cf.map_or(&[], |c| &c.constraints));
        f.request = f
            .request
            .as_ref()
            .map(|u| keep_usage(u, cf.and_then(|c| c.request.as_ref())));
        f.response = f
            .response
            .as_ref()
            .map(|u| keep_usage(u, cf.and_then(|c| c.response.as_ref())));
    }
    out
}

fn fill_union(prev: &Union, cur: Option<&Union>) -> Union {
    let mut out = prev.clone();
    if let Some(c) = cur {
        out.doc = c.doc.clone();
        out.section = c.section.clone();
    }
    out.members = keep(&prev.members, cur.map(|c| &c.members));
    out.discriminator = keep_opt(
        prev.discriminator.as_ref(),
        cur.and_then(|c| c.discriminator.as_ref()),
    );
    out
}

fn fill_method(prev: &Method, cur: &Method) -> Method {
    let mut out = prev.clone();
    out.doc = cur.doc.clone();
    out.section = cur.section.clone();
    out.returns = keep(&prev.returns, Some(&cur.returns));
    for p in &mut out.params {
        let cp = cur.params.iter().find(|c| c.name == p.name);
        if let Some(cp) = cp {
            p.doc = cp.doc.clone();
        }
        p.ty = keep(&p.ty, cp.map(|c| &c.ty));
        p.required = keep(&p.required, cp.map(|c| &c.required));
        p.constant = keep_opt(p.constant.as_ref(), cp.and_then(|c| c.constant.as_ref()));
        p.default = keep_opt(p.default.as_ref(), cp.and_then(|c| c.default.as_ref()));
        p.values = keep_opt(p.values.as_ref(), cp.and_then(|c| c.values.as_ref()));
        p.constraints = keep_constraints(&p.constraints, cp.map_or(&[], |c| &c.constraints));
    }
    out
}

/// Replaces every unchanged entity by its previous merged form, then appends, in the previous IR's order, the
/// entities those forms need that the HTML lacks: the request twins of unchanged types and everything they
/// reference transitively.
fn fill(ir: &mut Ir, html: &Ir, prev: &Previous) {
    let same = unchanged(html, &prev.html);
    let old = &prev.merged;
    // ponytail: an unchanged entity the previous merged IR dropped (an HTML member of a re-split union) keeps its
    // HTML node, unreferenced; drop it too if C-09 trips over such leftovers
    for t in &mut ir.types {
        if let (true, Some(p)) = (
            same.contains(&format!("types.{}", t.name)),
            find_ty(old, &t.name),
        ) {
            *t = fill_type(p, Some(t));
        }
    }
    for u in &mut ir.unions {
        if let (true, Some(p)) = (
            same.contains(&format!("unions.{}", u.name)),
            find_union(old, &u.name),
        ) {
            *u = fill_union(p, Some(u));
        }
    }
    for m in &mut ir.methods {
        if let (true, Some(p)) = (
            same.contains(&format!("methods.{}", m.name)),
            find_method(old, &m.name),
        ) {
            *m = fill_method(p, m);
        }
    }

    let known = |ir: &Ir| -> BTreeSet<String> {
        let enums = ir.enums.iter().map(|e| e.name.as_str());
        names(ir)
            .into_iter()
            .chain(enums)
            .map(str::to_owned)
            .collect()
    };
    let (present, old_known) = (known(ir), known(old));
    let mut wanted: Vec<String> = twins(old, &prev.html)
        .into_iter()
        .filter(|(_, x)| {
            same.contains(&format!("types.{x}")) || same.contains(&format!("unions.{x}"))
        })
        .map(|(i, _)| i)
        .collect();
    wanted.extend(dangling_names(ir));
    let old_refs: BTreeMap<String, Vec<String>> = entity_refs(old)
        .into_iter()
        .map(|(k, r)| (k, r.into_iter().map(|(_, n)| n).collect()))
        .collect();
    let mut carry = BTreeSet::new();
    while let Some(name) = wanted.pop() {
        if present.contains(&name) || !old_known.contains(&name) || !carry.insert(name.clone()) {
            continue;
        }
        for kind in ["types", "unions"] {
            wanted.extend(
                old_refs
                    .get(&format!("{kind}.{name}"))
                    .into_iter()
                    .flatten()
                    .cloned(),
            );
        }
    }
    let types = old.types.iter().filter(|t| carry.contains(&t.name));
    ir.types.extend(types.map(|t| fill_type(t, None)));
    let unions = old.unions.iter().filter(|u| carry.contains(&u.name));
    ir.unions.extend(unions.map(|u| fill_union(u, None)));
    for e in old.enums.iter().filter(|e| carry.contains(&e.name)) {
        let mut e = e.clone();
        e.values = keep(&e.values, None);
        ir.enums.push(e);
    }
}

fn dangling_names(ir: &Ir) -> Vec<String> {
    let mut known = names(ir);
    known.extend(ir.enums.iter().map(|e| e.name.as_str()));
    let mut out = Vec::new();
    for (_, r) in entity_refs(ir) {
        out.extend(
            r.into_iter()
                .map(|(_, n)| n)
                .filter(|n| !known.contains(n.as_str())),
        );
    }
    out
}

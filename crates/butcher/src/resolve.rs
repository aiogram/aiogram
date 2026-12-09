//! Resolution passes (C-09, v4/research/02 §3, 19 D107/D109/D118): the merged [`Ir`] plus the overlay -> the emit IR
//! ([`Emit`]) every emitter reads. Nothing is written: `butcher build` runs [`resolve`] as a check, and emitters
//! recompute it from `ir.json` and the overlay.
//!
//! Passes, in order:
//! 1. **Twins (D18).** `InputX` is a twin of `X` when both are in the merged IR (two types or two unions), the page
//!    documents `X` and not `InputX`; `twins.toml` `merge = false` keeps a pair apart. Every ref to `InputX` becomes
//!    `X`. The merged type keeps `X`'s fields, order and docs, then appends the `InputX`-only fields the page documents
//!    on `X` (with the page's doc); an `InputX`-only field the page lacks is dropped ([`TwinMerge::dropped`]). A
//!    field in both takes `request` from `InputX` and `response` from `X` (D118); their types must be equal, except
//!    `True` vs `Boolean`, which merges to `Boolean` with `constant: true` kept on the `True` side. A union twin adds
//!    its members to `X`'s (a union listing both keeps `X` once) and merges the discriminator mappings; a
//!    discriminator that misses a member is dropped, so `unions.toml` decides (unless two tags clash: that is the
//!    error). An overlay entry that still names a merged `InputX`, and a `twins.toml` entry or `required` override
//!    that acts on nothing, are errors. [`dsl::apply`] then runs on the merged IR, so shortcuts and event paths
//!    name `X`.
//! 2. **Names (D109).** The Python name is the `names.toml` rename or the wire name. It must be an identifier, not a
//!    keyword, unique in its type, and outside the type's reserved set: [`BASE_RESERVED`], [`UPDATE_RESERVED`] on
//!    `Update`, the names of `shortcuts/<Type>.toml` and the type's `*_ext.pyi` helpers, and `decode_error` for the
//!    common fields of a decoded union. Exact names, not prefixes: `model_custom_emoji_id` is legal.
//! 3. **Requiredness.** A field is required when every direction it has requires it; a merged twin field only when
//!    both shapes have it and both require it. `twins.toml` `required` overrides.
//! 4. **Unions (D85, D107).** A union is decoded when it is reachable from a method's `returns` or from a response /
//!    both-direction type, through fields with a `response` usage, refs, arrays and members; otherwise it is
//!    request-only (no `Unknown`, no common fields). A decoded union decodes by its schema discriminator, else by its
//!    `unions.toml` rule (`tag` or `rules`); a decoded union with neither is an error. An inline union of two or more
//!    named types on a field (`Message.dice`) is classified the same way, its rule keyed `"<Type>.<field>"`.
//! 5. **Datetime.** `datetime.toml` marks fields and params; an unlisted integer one whose doc says `Unix time` is a
//!    warning.
//! 6. **Enums.** The IR's enums, then `enums/*.toml` (`parse`, `multi_parse`, `static`, `extract`), members named
//!    UPPER_SNAKE after their value; a name collision is an error, and so is `enums/ContentType.toml` (removed, 11 §1).

use std::collections::{BTreeMap, BTreeSet};

use regex::Regex;
use serde_json::Value;

use crate::Error;
use crate::dsl::{self, Helpers};
use crate::ir::{
    self, Direction, Discriminator, ErrorEntry, EventContext, Field, Header, Ir, Prim, Shortcut,
    TypeRef,
};
use crate::overlay::Overlay;
use crate::overlay::check::{KEYWORDS, is_identifier};
use crate::overlay::schema::Rule;

/// The base-class surface of every generated type (01 §3.7, D91/D95), `model_fields` included: removed, still
/// hinting. Synced by hand with the base-class plan; a test pins it.
pub const BASE_RESERVED: [&str; 16] = [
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
];

/// Reserved on `Update` only.
pub const UPDATE_RESERVED: [&str; 2] = ["event_type", "event"];

/// Reserved for the common fields of a decoded union: the attribute of its `Unknown…` variant.
pub const UNKNOWN_RESERVED: &str = "decode_error";

/// The emit IR. Lists keep the merged IR's order; `InputX` twins are gone.
#[derive(Debug, Clone, PartialEq)]
pub struct Emit {
    pub header: Header,
    pub types: Vec<EmitType>,
    pub methods: Vec<EmitMethod>,
    pub unions: Vec<EmitUnion>,
    /// Inline unions of two or more named types, on type fields and method params.
    pub inline_unions: Vec<EmitInlineUnion>,
    pub enums: Vec<EmitEnum>,
    pub errors: Vec<ErrorEntry>,
    pub shortcuts: Vec<Shortcut>,
    pub events: Vec<EventContext>,
    /// The computed twin list, sorted by the documented name; `check` (C-23) compares it with the previous one.
    pub twins: Vec<TwinMerge>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct TwinMerge {
    /// `"ChatPermissions"`
    pub documented: String,
    /// `"InputChatPermissions"`
    pub input: String,
    /// `InputX`-only fields the page does not document on `X`.
    pub dropped: Vec<String>,
}

/// `ty.fields` is empty: the fields moved to [`EmitType::fields`].
#[derive(Debug, Clone, PartialEq)]
pub struct EmitType {
    pub ty: ir::Type,
    pub fields: Vec<EmitField>,
}

/// `field.request` / `field.response` keep the direction facts (D118); `required` is the class-level answer. A twin
/// field merged from `True` and `Boolean` is a `Boolean` whose `True` side holds `constant: true`.
#[derive(Debug, Clone, PartialEq)]
pub struct EmitField {
    pub field: Field,
    pub python: String,
    pub required: bool,
    pub datetime: bool,
}

/// `method.params` is empty: the params moved to [`EmitMethod::params`].
#[derive(Debug, Clone, PartialEq)]
pub struct EmitMethod {
    pub method: ir::Method,
    pub params: Vec<EmitParam>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EmitParam {
    pub param: ir::Param,
    pub python: String,
    pub datetime: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EmitUnion {
    pub union: ir::Union,
    /// Decoded from responses: gets an `Unknown<Union>` variant.
    pub decoded: bool,
    /// `Some` exactly when `decoded`.
    pub decode: Option<Decode>,
    /// Response fields every member has with an equal type and Python name; decoded unions only.
    pub common: Vec<CommonField>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EmitInlineUnion {
    /// The type (or method) holding it.
    pub owner: String,
    /// The field (or param) wire name.
    pub field: String,
    pub members: Vec<TypeRef>,
    pub decoded: bool,
    pub decode: Option<Decode>,
    pub common: Vec<CommonField>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Decode {
    /// Tag field wire name; tag value -> member type name.
    Tag {
        field: String,
        mapping: BTreeMap<String, String>,
    },
    /// `unions.toml` predicates; the first match wins, no match decodes as `Unknown`.
    Rules(Vec<Rule>),
}

#[derive(Debug, Clone, PartialEq)]
pub struct CommonField {
    pub name: String,
    pub python: String,
    pub ty: TypeRef,
    /// Required in the responses of every member.
    pub required: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EmitEnum {
    pub name: String,
    pub doc: String,
    /// UPPER_SNAKE member name -> value, in source order.
    pub members: Vec<(String, Value)>,
}

/// Runs every pass on `ir` (the merged IR) with `html` (the page IR: what is documented). `helpers` lists the
/// hand-written `*_ext.pyi` helpers per type. `Err` holds every error of every pass.
pub fn resolve(
    ir: &Ir,
    html: &Ir,
    overlay: &Overlay,
    helpers: &Helpers,
) -> Result<Emit, Vec<Error>> {
    let mut cx = Cx {
        overlay,
        helpers,
        errors: Vec::new(),
        warnings: Vec::new(),
    };
    let mut ir = ir.clone();
    let (twins, twin_required) = cx.twins(&mut ir, html);
    if let Err(errors) = dsl::apply(&mut ir, overlay, helpers) {
        cx.errors.extend(errors.iter().map(ToString::to_string));
    }
    let types: Vec<EmitType> = ir.types.iter().map(|t| cx.ty(t, &twin_required)).collect();
    let methods = ir.methods.iter().map(|m| cx.method(m)).collect();
    let (unions, inline_unions) = cx.unions(&ir, &types);
    let enums = cx.enums(&ir);
    if !cx.errors.is_empty() {
        return Err(cx.errors.into_iter().map(Error::Build).collect());
    }
    Ok(Emit {
        header: ir.header,
        types,
        methods,
        unions,
        inline_unions,
        enums,
        errors: ir.errors,
        shortcuts: ir.shortcuts,
        events: ir.events,
        twins,
        warnings: cx.warnings,
    })
}

/// The inline union of `r` (through arrays) when it has two or more named members.
pub(crate) fn inline_union(r: &TypeRef) -> Option<&[TypeRef]> {
    match r {
        TypeRef::Array(inner) => inline_union(inner),
        TypeRef::Union(items) => {
            let refs = items
                .iter()
                .filter(|i| matches!(i, TypeRef::Ref(_)))
                .count();
            (refs >= 2).then_some(items.as_slice())
        }
        TypeRef::Prim(_) | TypeRef::Ref(_) => None,
    }
}

struct Cx<'a> {
    overlay: &'a Overlay,
    helpers: &'a Helpers,
    errors: Vec<String>,
    warnings: Vec<String>,
}

/// type -> field -> requiredness of a merged twin field.
type TwinRequired = BTreeMap<String, BTreeMap<String, bool>>;

impl Cx<'_> {
    fn fail(&mut self, at: &str, message: impl std::fmt::Display) {
        self.errors.push(format!("{at}: {message}"));
    }

    // ---- pass 1: twins ----

    fn twins(&mut self, ir: &mut Ir, html: &Ir) -> (Vec<TwinMerge>, TwinRequired) {
        let names = |ir: &Ir| -> BTreeSet<String> {
            let types = ir.types.iter().map(|t| t.name.clone());
            types
                .chain(ir.unions.iter().map(|u| u.name.clone()))
                .collect()
        };
        let (page, merged) = (names(html), names(ir));
        // every computed twin, before `twins.toml` `merge = false`
        let candidates: BTreeMap<String, String> = merged
            .iter()
            .filter_map(|n| {
                let x = n.strip_prefix("Input")?;
                let twin = merged.contains(x) && page.contains(x) && !page.contains(n);
                twin.then(|| (n.clone(), x.to_owned()))
            })
            .collect();
        let pairs: BTreeMap<String, String> = candidates
            .iter()
            .filter(|(_, x)| self.overlay.twins.get(*x).is_none_or(|t| t.merge))
            .map(|(n, x)| (n.clone(), x.clone()))
            .collect();
        rename_refs(ir, &pairs);
        self.stale_twin_keys(&pairs, &candidates, ir);

        let mut out = Vec::new();
        let mut required = TwinRequired::new();
        for (input, x) in &pairs {
            let mut dropped = Vec::new();
            let ti = ir.types.iter().position(|t| t.name == *input);
            let tx = ir.types.iter().position(|t| t.name == *x);
            let ui = ir.unions.iter().position(|u| u.name == *input);
            let ux = ir.unions.iter().position(|u| u.name == *x);
            match (ti, tx, ui, ux) {
                (Some(ti), Some(tx), _, _) => {
                    let page_x = html.types.iter().find(|t| t.name == *x);
                    let input_ty = ir.types[ti].clone();
                    let req = self.merge_type(&mut ir.types[tx], input_ty, page_x, &mut dropped);
                    required.insert(x.clone(), req);
                    ir.types.remove(ti);
                }
                (_, _, Some(ui), Some(ux)) => {
                    let input_union = ir.unions.remove(ui);
                    let ux = if ui < ux { ux - 1 } else { ux };
                    let u = &mut ir.unions[ux];
                    for m in input_union.members.value {
                        if !u.members.value.contains(&m) {
                            u.members.value.push(m);
                        }
                    }
                    for o in input_union.other {
                        if !u.other.contains(&o) {
                            u.other.push(o);
                        }
                    }
                    // one tag field: the mappings merge; a discriminator that misses a member decides nothing
                    // (after a clash it stays: the clash is the error to fix)
                    let mut clash = false;
                    let mut d = match (u.discriminator.take(), input_union.discriminator) {
                        (Some(a), Some(b)) if a.value.field != b.value.field => None,
                        (Some(mut a), Some(b)) => {
                            for (tag, m) in b.value.mapping {
                                // on a clash `X`'s member stays
                                let kept = a.value.mapping.entry(tag.clone()).or_insert(m.clone());
                                if *kept != m {
                                    let message = format!("tag `{tag}` maps to two members");
                                    self.fail(x, message);
                                    clash = true;
                                }
                            }
                            Some(a)
                        }
                        (a, b) => a.or(b),
                    };
                    let mapped = |d: &ir::Fact<Discriminator>| {
                        u.members
                            .value
                            .iter()
                            .all(|m| d.value.mapping.values().any(|v| v == m))
                    };
                    if !clash && !d.as_ref().is_some_and(mapped) {
                        d = None;
                    }
                    u.discriminator = d;
                }
                _ => {
                    self.fail(
                        input,
                        format!("twin of `{x}`, but not both types or both unions"),
                    );
                    continue;
                }
            }
            out.push(TwinMerge {
                documented: x.clone(),
                input: input.clone(),
                dropped,
            });
        }
        out.sort_by(|a, b| a.documented.cmp(&b.documented));
        (out, required)
    }

    /// An overlay entry keyed by a merged-away `InputX`: `Overlay::check` (on the merged IR) accepts it, resolve would
    /// silently skip it.
    fn stale_twin_keys(
        &mut self,
        pairs: &BTreeMap<String, String>,
        candidates: &BTreeMap<String, String>,
        ir: &Ir,
    ) {
        let o = self.overlay;
        let files: [(&str, Vec<&String>); 9] = [
            ("names.toml", o.names.types.keys().collect()),
            ("datetime.toml", o.datetime.types.keys().collect()),
            ("defaults.toml", o.defaults.types.keys().collect()),
            ("display.toml", o.display.types.keys().collect()),
            ("docs.toml", o.docs.types.keys().collect()),
            ("layout.toml", o.layout.keys().collect()),
            ("bases.toml", o.bases.keys().collect()),
            ("unions.toml", o.unions.keys().collect()),
            ("shortcuts/", o.shortcuts.keys().collect()),
        ];
        for (file, keys) in files {
            for key in keys {
                // an inline-union key is `<Type>.<field>`
                let (ty, rest) = key.split_at(key.find('.').unwrap_or(key.len()));
                if let Some(x) = pairs.get(ty) {
                    let message =
                        format!("`{ty}` is merged into `{x}` (D18): key the entry by `{x}{rest}`");
                    self.fail(&format!("{file}: {key}"), message);
                }
            }
        }
        for (key, rule) in &o.unions {
            for r in rule.rules.iter().filter(|r| pairs.contains_key(&r.member)) {
                let x = &pairs[&r.member];
                let message = format!("rule member `{}` is merged into `{x}` (D18)", r.member);
                self.fail(&format!("unions.toml: {key}"), message);
            }
        }
        // an entry acts only on a computed twin; a `required` override only on a merged type twin
        for (x, twin) in &o.twins {
            if !candidates.values().any(|v| v == x) {
                let message = format!("no effect: `{x}` has no schema-only twin `Input{x}`");
                self.fail(&format!("twins.toml: {x}"), message);
                continue;
            }
            let ty = ir.types.iter().any(|t| t.name == *x);
            let merged = ty && twin.merge && pairs.values().any(|v| v == x);
            if !twin.required.is_empty() && !merged {
                let at = format!("twins.toml: {x}.required");
                self.fail(&at, "no effect: not a merged type twin");
            }
        }
    }

    /// Merges `input` into `x`; returns the requiredness of every merged field.
    fn merge_type(
        &mut self,
        x: &mut ir::Type,
        input: ir::Type,
        page_x: Option<&ir::Type>,
        dropped: &mut Vec<String>,
    ) -> BTreeMap<String, bool> {
        let mut both = BTreeSet::new();
        for mut g in input.fields {
            if let Some(f) = x.fields.iter_mut().find(|f| f.name == g.name) {
                if f.ty.value != g.ty.value {
                    let pair = [&f.ty.value, &g.ty.value];
                    let (t, b) = (TypeRef::Prim(Prim::True), TypeRef::Prim(Prim::Bool));
                    if pair.contains(&&t) && pair.contains(&&b) {
                        // the class field is a `Boolean`; the side that was `True` keeps it as its constant (D118)
                        let side = if f.ty.value == t {
                            f.response.as_mut()
                        } else {
                            g.request.as_mut()
                        };
                        if let Some(u) = side {
                            u.constant = Some(ir::Fact::explicit(Value::Bool(true)));
                        }
                        f.ty.value = b;
                    } else {
                        self.fail(
                            &format!("{}.{}", x.name, f.name),
                            format!(
                                "twin field types differ: {:?} in `{}`, {:?} in `{}`",
                                f.ty.value, x.name, g.ty.value, input.name
                            ),
                        );
                    }
                }
                // request-side facts of `InputX` stay: a value set only one side has, every constraint
                match (&f.values, g.values) {
                    (Some(a), Some(b)) if a.value != b.value => self.fail(
                        &format!("{}.{}", x.name, f.name),
                        format!(
                            "twin field value sets differ in `{}` and `{}`",
                            x.name, input.name
                        ),
                    ),
                    (None, b) => f.values = b,
                    _ => {}
                }
                for c in g.constraints {
                    if !f.constraints.contains(&c) {
                        f.constraints.push(c);
                    }
                }
                f.request = g.request;
                both.insert(g.name);
            } else if let Some(page) =
                page_x.and_then(|p| p.fields.iter().find(|f| f.name == g.name))
            {
                x.fields.push(Field {
                    doc: page.doc.clone(),
                    ..g
                });
            } else {
                dropped.push(g.name);
            }
        }
        if x.direction.value != input.direction.value {
            x.direction.value = Direction::Both;
        }
        let overrides = self.overlay.twins.get(&x.name).map(|t| &t.required);
        for f in overrides.into_iter().flat_map(|o| o.keys()) {
            if !x.fields.iter().any(|g| g.name == *f) {
                let at = format!("twins.toml: {}.required.{f}", x.name);
                self.fail(
                    &at,
                    "no such field after the merge (dropped, or never on either shape)",
                );
            }
        }
        x.fields
            .iter()
            .map(|f| {
                let derived = both.contains(&f.name)
                    && f.request.as_ref().is_some_and(|u| u.required.value)
                    && f.response.as_ref().is_some_and(|u| u.required.value);
                let set = overrides.and_then(|o| o.get(&f.name)).copied();
                (f.name.clone(), set.unwrap_or(derived))
            })
            .collect()
    }

    // ---- passes 2, 3, 5: names, requiredness, datetime ----

    fn reserved(&self, ty: &str) -> BTreeSet<String> {
        let mut set: BTreeSet<String> = BASE_RESERVED.map(str::to_owned).into();
        if ty == "Update" {
            set.extend(UPDATE_RESERVED.map(str::to_owned));
        }
        if let Some(s) = self.overlay.shortcuts.get(ty) {
            set.extend(s.keys().cloned());
        }
        if let Some(h) = self.helpers.get(ty) {
            set.extend(h.keys().cloned());
        }
        set
    }

    /// The Python name of `wire`, checked; `seen` holds the names taken so far in the same type or method.
    fn python(
        &mut self,
        at: &str,
        wire: &str,
        rename: Option<&String>,
        reserved: &BTreeSet<String>,
        seen: &mut BTreeMap<String, String>,
    ) -> String {
        let py = rename.map_or(wire, String::as_str).to_owned();
        if !is_identifier(&py) || KEYWORDS.contains(&py.as_str()) {
            self.fail(
                at,
                format!("`{py}` is not a Python identifier (or is a keyword); add a rename to names.toml"),
            );
        } else if reserved.contains(&py) {
            self.fail(
                at,
                format!("collision with reserved name `{py}`; add a rename to names.toml"),
            );
        } else if let Some(other) = seen.insert(py.clone(), wire.to_owned()) {
            self.fail(
                at,
                format!("Python name `{py}` is also the name of `{other}`"),
            );
        }
        py
    }

    fn datetime(&mut self, at: &str, listed: bool, ty: &TypeRef, doc: &str) -> bool {
        let int = matches!(ty, TypeRef::Prim(Prim::Int | Prim::Int32 | Prim::Int64));
        if !listed && int && doc.contains("Unix time") {
            self.warnings.push(format!(
                "{at}: an integer documented as Unix time is not in datetime.toml"
            ));
        }
        listed
    }

    fn ty(&mut self, t: &ir::Type, twin_required: &TwinRequired) -> EmitType {
        let overlay = self.overlay;
        let reserved = self.reserved(&t.name);
        let renames = overlay.names.types.get(&t.name);
        let listed = overlay.datetime.types.get(&t.name);
        let twin = twin_required.get(&t.name);
        let mut seen = BTreeMap::new();
        let fields = t
            .fields
            .iter()
            .map(|f| {
                let at = format!("{}.{}", t.name, f.name);
                let rename = renames.and_then(|r| r.get(&f.name));
                let python = self.python(&at, &f.name, rename, &reserved, &mut seen);
                let required = match twin.and_then(|r| r.get(&f.name)) {
                    Some(r) => *r,
                    None => {
                        let usages = [&f.request, &f.response];
                        usages.iter().any(|u| u.is_some())
                            && usages.iter().copied().flatten().all(|u| u.required.value)
                    }
                };
                let listed = listed.is_some_and(|l| l.contains(&f.name));
                let datetime = self.datetime(&at, listed, &f.ty.value, &f.doc);
                EmitField {
                    field: f.clone(),
                    python,
                    required,
                    datetime,
                }
            })
            .collect();
        EmitType {
            ty: ir::Type {
                fields: Vec::new(),
                ..t.clone()
            },
            fields,
        }
    }

    fn method(&mut self, m: &ir::Method) -> EmitMethod {
        let overlay = self.overlay;
        let renames = overlay.names.methods.get(&m.name);
        let listed = overlay.datetime.methods.get(&m.name);
        let mut seen = BTreeMap::new();
        let params = m
            .params
            .iter()
            .map(|p| {
                let at = format!("{}.{}", m.name, p.name);
                let rename = renames.and_then(|r| r.get(&p.name));
                let python = self.python(&at, &p.name, rename, &BTreeSet::new(), &mut seen);
                let listed = listed.is_some_and(|l| l.contains(&p.name));
                let datetime = self.datetime(&at, listed, &p.ty.value, &p.doc);
                EmitParam {
                    param: p.clone(),
                    python,
                    datetime,
                }
            })
            .collect();
        EmitMethod {
            method: ir::Method {
                params: Vec::new(),
                ..m.clone()
            },
            params,
        }
    }

    // ---- pass 4: unions ----

    fn unions(&mut self, ir: &Ir, types: &[EmitType]) -> (Vec<EmitUnion>, Vec<EmitInlineUnion>) {
        let mut reach = Reach {
            ir,
            seen: BTreeSet::new(),
            inline: BTreeSet::new(),
        };
        for m in &ir.methods {
            reach.walk(&m.returns.value, None);
        }
        for t in &ir.types {
            if t.direction.value != Direction::Request {
                reach.visit(&t.name);
            }
        }
        let unions = ir
            .unions
            .iter()
            .map(|u| {
                let decoded = reach.seen.contains(&u.name);
                let members = &u.members.value;
                let (decode, common) = if decoded {
                    let decode = self.decode(&u.name, members, u.discriminator.as_ref(), ir);
                    let common = self.common(&u.name, members, !u.other.is_empty(), types);
                    (decode, common)
                } else {
                    (None, Vec::new())
                };
                EmitUnion {
                    union: u.clone(),
                    decoded,
                    decode,
                    common,
                }
            })
            .collect();

        let fields = ir.types.iter().flat_map(|t| {
            t.fields
                .iter()
                .map(move |f| (&t.name, &f.name, &f.ty.value))
        });
        let params = ir.methods.iter().flat_map(|m| {
            m.params
                .iter()
                .map(move |p| (&m.name, &p.name, &p.ty.value))
        });
        let mut inline = Vec::new();
        for (owner, field, ty) in fields.chain(params) {
            let Some(items) = inline_union(ty) else {
                continue;
            };
            let key = format!("{owner}.{field}");
            let decoded = reach.inline.contains(&key);
            let (decode, common) = if decoded {
                let named: Vec<String> = items
                    .iter()
                    .filter_map(|i| match i {
                        TypeRef::Ref(n) => Some(n.clone()),
                        _ => None,
                    })
                    .collect();
                let others = named.len() != items.len();
                let decode = self.decode(&key, &named, None, ir);
                (decode, self.common(&key, &named, others, types))
            } else {
                (None, Vec::new())
            };
            inline.push(EmitInlineUnion {
                owner: owner.clone(),
                field: field.clone(),
                members: items.to_vec(),
                decoded,
                decode,
                common,
            });
        }
        (unions, inline)
    }

    fn decode(
        &mut self,
        name: &str,
        members: &[String],
        discriminator: Option<&ir::Fact<Discriminator>>,
        ir: &Ir,
    ) -> Option<Decode> {
        let rule = self.overlay.unions.get(name);
        if rule.is_some_and(|r| r.tag.is_some() && !r.rules.is_empty()) {
            self.fail(name, "unions.toml: needs exactly one of `tag`, `rules`");
            return None;
        }
        if let Some(d) = discriminator {
            return Some(Decode::Tag {
                field: d.value.field.clone(),
                mapping: d.value.mapping.clone(),
            });
        }
        // an entry with neither `tag` nor `rules` decides nothing (`build` does not run `Overlay::check`)
        let Some(rule) = rule.filter(|r| r.tag.is_some() || !r.rules.is_empty()) else {
            self.fail(
                name,
                "decoded union without a discriminator; add a `tag` or `rules` to unions.toml (D107)",
            );
            return None;
        };
        let Some(tag) = &rule.tag else {
            return Some(Decode::Rules(rule.rules.clone()));
        };
        let mut mapping = BTreeMap::new();
        for m in members {
            let field = ir
                .types
                .iter()
                .find(|t| t.name == *m)
                .and_then(|t| t.fields.iter().find(|f| f.name == *tag));
            match field.and_then(single_value) {
                Some(v) => {
                    let key = v.as_str().map_or_else(|| v.to_string(), str::to_owned);
                    if let Some(other) = mapping.insert(key.clone(), m.clone()) {
                        self.fail(
                            name,
                            format!("`{tag}` = `{key}` in both `{other}` and `{m}`"),
                        );
                    }
                }
                None => self.fail(
                    name,
                    format!("member `{m}` has no single-valued field `{tag}`"),
                ),
            }
        }
        Some(Decode::Tag {
            field: tag.clone(),
            mapping,
        })
    }

    /// Fields of every member with an equal type; none when a member is not a named type.
    fn common(
        &mut self,
        name: &str,
        members: &[String],
        others: bool,
        types: &[EmitType],
    ) -> Vec<CommonField> {
        let shapes: Option<Vec<&EmitType>> = members
            .iter()
            .map(|m| types.iter().find(|t| t.ty.name == *m))
            .collect();
        let (Some(shapes), false) = (shapes, others) else {
            return Vec::new();
        };
        // `Unknown<Union>` is decoded from responses: response fields only, response requiredness
        let response = |f: &&EmitField| f.field.response.is_some();
        let first = shapes
            .first()
            .map(|t| t.fields.as_slice())
            .unwrap_or_default();
        let rest = shapes.get(1..).unwrap_or_default();
        let mut out = Vec::new();
        for f in first.iter().filter(response) {
            let same: Option<Vec<&EmitField>> = rest
                .iter()
                .map(|t| {
                    t.fields.iter().filter(response).find(|g| {
                        g.field.name == f.field.name && g.field.ty.value == f.field.ty.value
                    })
                })
                .collect();
            let Some(same) = same else { continue };
            let at = format!("{name}.{}", f.field.name);
            if let Some(g) = same.iter().find(|g| g.python != f.python) {
                let message = format!(
                    "common field is `{}` in one member, `{}` in another",
                    f.python, g.python
                );
                self.fail(&at, message);
            } else if f.python == UNKNOWN_RESERVED {
                self.fail(
                    &at,
                    format!("collision with reserved name `{UNKNOWN_RESERVED}`; add a rename to names.toml"),
                );
            }
            let required =
                |g: &EmitField| g.field.response.as_ref().is_some_and(|u| u.required.value);
            out.push(CommonField {
                name: f.field.name.clone(),
                python: f.python.clone(),
                ty: f.field.ty.value.clone(),
                required: required(f) && same.iter().all(|g| required(g)),
            });
        }
        out
    }

    // ---- pass 6: enums ----

    fn enums(&mut self, ir: &Ir) -> Vec<EmitEnum> {
        let overlay = self.overlay;
        let mut out = Vec::new();
        for e in &ir.enums {
            if !overlay.enums.contains_key(&e.name) {
                let members = self.members(&e.name, e.values.value.clone());
                out.push(EmitEnum {
                    name: e.name.clone(),
                    doc: e.doc.clone(),
                    members,
                });
            }
        }
        for (name, def) in &overlay.enums {
            let at = format!("enums/{name}.toml");
            if name == "ContentType" {
                self.fail(
                    &at,
                    "`ContentType` is removed in 4.0 (11 §1): delete the file",
                );
                continue;
            }
            let mut values = Vec::new();
            if let Some(p) = &def.parse {
                let owner =
                    p.ty.as_ref()
                        .or(p.method.as_ref())
                        .map_or("", String::as_str);
                if let Some(doc) = self.doc(&at, ir, owner, &p.field) {
                    values.extend(self.captures(&at, &p.regexp, doc, false));
                }
            }
            if let Some(p) = &def.multi_parse {
                for t in &p.types {
                    if let Some(doc) = self.doc(&at, ir, t, &p.field) {
                        let found = self.captures(&at, &p.regexp, doc, true);
                        if found.is_empty() {
                            self.fail(
                                &at,
                                format!("`{}` finds nothing in `{t}.{}`", p.regexp, p.field),
                            );
                        }
                        values.extend(found);
                    }
                }
            }
            if let Some(x) = &def.extract {
                match ir.types.iter().find(|t| t.name == x.ty) {
                    Some(t) => values.extend(
                        t.fields
                            .iter()
                            .filter(|f| !x.exclude.contains(&f.name))
                            .map(|f| Value::String(f.name.clone())),
                    ),
                    None => self.fail(&at, format!("no type `{}`", x.ty)),
                }
            }
            let mut members = self.members(&at, values);
            for (k, v) in def.static_members.iter().flatten() {
                if members.iter().any(|(n, _)| n == k) {
                    self.fail(&at, format!("member `{k}` is defined twice"));
                }
                members.push((k.clone(), v.clone()));
            }
            out.push(EmitEnum {
                name: name.clone(),
                doc: def.doc.clone().unwrap_or_default(),
                members,
            });
        }
        out
    }

    /// The doc of field `owner.name` (a type) or param `owner.name` (a method).
    fn doc<'i>(&mut self, at: &str, ir: &'i Ir, owner: &str, name: &str) -> Option<&'i str> {
        let field = ir.types.iter().find(|t| t.name == owner).map(|t| {
            t.fields
                .iter()
                .find(|f| f.name == name)
                .map(|f| f.doc.as_str())
        });
        let param = ir.methods.iter().find(|m| m.name == owner).map(|m| {
            m.params
                .iter()
                .find(|p| p.name == name)
                .map(|p| p.doc.as_str())
        });
        let found = field.or(param).flatten();
        if found.is_none() {
            self.fail(at, format!("no field or param `{owner}.{name}`"));
        }
        found
    }

    /// Capture group 1 (or the whole match) of every match of `regexp` in `doc`; the first one only when `first`.
    fn captures(&mut self, at: &str, regexp: &str, doc: &str, first: bool) -> Vec<Value> {
        let re = match Regex::new(regexp) {
            Ok(re) => re,
            Err(e) => {
                self.fail(at, format!("bad regexp `{regexp}`: {e}"));
                return Vec::new();
            }
        };
        let all = re
            .captures_iter(doc)
            .filter_map(|c| c.get(1).or_else(|| c.get(0)));
        let all = all.map(|m| Value::String(m.as_str().to_owned()));
        if first {
            all.take(1).collect()
        } else {
            all.collect()
        }
    }

    /// UPPER_SNAKE names for `values`, duplicates dropped; two values with one name are an error.
    fn members(&mut self, at: &str, values: Vec<Value>) -> Vec<(String, Value)> {
        let mut out: Vec<(String, Value)> = Vec::new();
        let mut seen = Vec::new();
        for v in values {
            if seen.contains(&v) {
                continue;
            }
            seen.push(v.clone());
            let name = upper_snake(&v);
            match out.iter().find(|(n, _)| *n == name) {
                Some((_, w)) => self.fail(at, format!("`{v}` and `{w}` both name `{name}`")),
                None => out.push((name, v)),
            }
        }
        out
    }
}

/// `"bot_command"` -> `BOT_COMMAND`, `"sendMessage"` -> `SEND_MESSAGE`; a leading digit or none gets `_`.
fn upper_snake(v: &Value) -> String {
    let text = v.as_str().map_or_else(|| v.to_string(), str::to_owned);
    let mut out = String::new();
    let mut prev_lower = false;
    for c in text.chars() {
        if c.is_ascii_uppercase() && prev_lower {
            out.push('_');
        }
        prev_lower = c.is_ascii_lowercase() || c.is_ascii_digit();
        out.push(if c.is_ascii_alphanumeric() {
            c.to_ascii_uppercase()
        } else {
            '_'
        });
    }
    if !out.starts_with(|c: char| c.is_ascii_alphabetic()) {
        out.insert(0, '_');
    }
    out
}

/// The one value a member's tag field can hold: a constant, or a one-value set.
fn single_value(f: &Field) -> Option<&Value> {
    // a `Boolean` is never single-valued, not even a twin field that keeps `constant: true` on one side
    if f.ty.value == TypeRef::Prim(Prim::Bool) {
        return None;
    }
    let constant = [&f.response, &f.request]
        .into_iter()
        .flatten()
        .find_map(|u| u.constant.as_ref());
    let one = f.values.as_ref().filter(|v| v.value.len() == 1);
    constant.map(|c| &c.value).or(one.map(|v| &v.value[0]))
}

/// Keeps the first of equal items.
fn dedup<T: PartialEq + Clone>(items: &mut Vec<T>) {
    let mut seen = Vec::new();
    items.retain(|i| {
        let new = !seen.contains(i);
        seen.push(i.clone());
        new
    });
}

/// Rewrites every ref through `map`; a union that ends up with a member twice keeps the first.
fn rename_refs(ir: &mut Ir, map: &BTreeMap<String, String>) {
    fn walk(r: &mut TypeRef, map: &BTreeMap<String, String>) {
        match r {
            TypeRef::Ref(n) => {
                if let Some(x) = map.get(n) {
                    x.clone_into(n);
                }
            }
            TypeRef::Array(inner) => walk(inner, map),
            TypeRef::Union(items) => {
                items.iter_mut().for_each(|i| walk(i, map));
                dedup(items);
            }
            TypeRef::Prim(_) => {}
        }
    }
    let name = |n: &mut String| {
        if let Some(x) = map.get(n) {
            x.clone_into(n);
        }
    };
    for t in &mut ir.types {
        t.fields.iter_mut().for_each(|f| walk(&mut f.ty.value, map));
    }
    for m in &mut ir.methods {
        m.params.iter_mut().for_each(|p| walk(&mut p.ty.value, map));
        walk(&mut m.returns.value, map);
    }
    for u in &mut ir.unions {
        u.members.value.iter_mut().for_each(name);
        u.other.iter_mut().for_each(|o| walk(o, map));
        // `InputX | X` becomes `X` once
        dedup(&mut u.members.value);
        dedup(&mut u.other);
        if let Some(d) = &mut u.discriminator {
            d.value.mapping.values_mut().for_each(name);
        }
    }
}

/// Response-side reachability: named unions (`seen`) and inline-union field keys (`inline`).
struct Reach<'a> {
    ir: &'a Ir,
    seen: BTreeSet<String>,
    inline: BTreeSet<String>,
}

impl Reach<'_> {
    fn walk(&mut self, r: &TypeRef, key: Option<String>) {
        match r {
            TypeRef::Prim(_) => {}
            TypeRef::Ref(n) => self.visit(n),
            TypeRef::Array(inner) => self.walk(inner, key),
            TypeRef::Union(items) => {
                if let Some(key) = key.filter(|_| inline_union(r).is_some()) {
                    self.inline.insert(key);
                }
                items.iter().for_each(|i| self.walk(i, None));
            }
        }
    }

    fn visit(&mut self, name: &str) {
        if !self.seen.insert(name.to_owned()) {
            return;
        }
        let ir = self.ir;
        if let Some(t) = ir.types.iter().find(|t| t.name == name) {
            for f in t.fields.iter().filter(|f| f.response.is_some()) {
                self.walk(&f.ty.value, Some(format!("{name}.{}", f.name)));
            }
        } else if let Some(u) = ir.unions.iter().find(|u| u.name == name) {
            u.members.value.iter().for_each(|m| self.visit(m));
            u.other.iter().for_each(|o| self.walk(o, None));
        }
    }
}

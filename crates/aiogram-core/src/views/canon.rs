//! Canonical `to_json()` bytes (B-06, D93, D108): one table-driven walk over JSON bytes.
//!
//! - Known fields come in table order under their wire names (`from_user` → `from`), then
//!   extras sorted by key. Object keys inside opaque / extra values are sorted too.
//! - No `null` member (array elements are kept), except on a field with a bot default
//!   ([`Model::bot_defaults`]): there an explicit `null` is part of the value, as 3.x keeps an
//!   explicit `None` apart from `Default(...)`. [`request`] (the encoder's form) keeps such a
//!   `null` on the top-level object only. Duplicate keys: the last one wins, as the decoder
//!   decides.
//! - Strings are re-escaped (`"`, `\`, controls; UTF-8 kept, so `\/` becomes `/`). Integers are
//!   written in decimal; floats in an `F64` field (and every float in a generic value) as
//!   `repr(float)`.
//! - A type's constants (a union member's tag) are always written.
//!
//! The same walk tells whether the object is hashable (D108): an extra holding a list or an
//! object makes it unhashable. Opaque fields count as hashable (their types come with C-18).

use std::io::Write;

use jiter::{Jiter, NumberAny, NumberInt, Peek};

use super::model::{Kid, Model, UnionModel};
use crate::conv::native::{number, string};
use crate::decode::{Kind, MAX_DEPTH};

/// A walk failure; both are a `ValueError` for the caller.
#[derive(Debug)]
pub(crate) enum CanonError {
    Json(String),
    Depth,
}

impl std::fmt::Display for CanonError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Json(message) => write!(f, "invalid JSON: {message}"),
            Self::Depth => write!(f, "nesting deeper than {MAX_DEPTH} levels"),
        }
    }
}

type CResult<T> = Result<T, CanonError>;

fn json(e: jiter::JiterError) -> CanonError {
    CanonError::Json(e.to_string())
}

/// The canonical bytes of an object of type `model`, and the first unhashable field
/// (`Type.field`), if any.
pub(crate) fn canonical(model: &Model, data: &[u8]) -> CResult<(Vec<u8>, Option<String>)> {
    walk_typed(model, data, true)
}

/// Canonical bytes for a request body: an explicit `null` member of a bot-default field is kept
/// at the top level only (the encoder decides there), and dropped in nested objects, as 3.x
/// `prepare_value` drops a `None` member. Object members only: a `null` array element is kept
/// (3.x drops it from lists too; a pre-existing difference of the canonical walk).
pub(crate) fn request(model: &Model, data: &[u8]) -> CResult<Vec<u8>> {
    walk_typed(model, data, false).map(|(bytes, _)| bytes)
}

fn walk_typed(
    model: &Model,
    data: &[u8],
    nested_nulls: bool,
) -> CResult<(Vec<u8>, Option<String>)> {
    let mut walk = Walk {
        unhashable: None,
        depth: 0,
        nested_nulls,
    };
    let mut jiter = Jiter::new(data);
    let mut out = Vec::with_capacity(data.len());
    let peek = jiter.peek().map_err(json)?;
    walk.typed(&mut jiter, peek, model, &mut out)?;
    jiter.finish().map_err(json)?;
    Ok((out, walk.unhashable))
}

/// One top-level member of canonical bytes: the field id (`None`: an extra), its key and the
/// value's byte range.
pub(crate) struct Member {
    pub(crate) id: Option<u16>,
    pub(crate) key: String,
    pub(crate) value: std::ops::Range<usize>,
}

/// The top-level members of the JSON object `data` (canonical bytes of `model`).
pub(crate) fn members(model: &Model, data: &[u8]) -> CResult<Vec<Member>> {
    let mut jiter = Jiter::new(data);
    let mut members = Vec::new();
    let mut key = jiter.next_object().map_err(json)?.map(str::to_owned);
    while let Some(name) = key {
        let peek = jiter.peek().map_err(json)?;
        let start = jiter.current_index();
        jiter.known_skip(peek).map_err(json)?;
        members.push(Member {
            id: model.table.lookup(name.as_bytes()),
            key: name,
            value: start..jiter.current_index(),
        });
        key = jiter.next_key().map_err(json)?.map(str::to_owned);
    }
    Ok(members)
}

struct Walk {
    unhashable: Option<String>,
    depth: u32,
    /// keep an explicit `null` of a bot-default field below the top level too
    nested_nulls: bool,
}

/// Where one member sorts: a field by id, an extra after every field by key.
#[derive(PartialEq, Eq, PartialOrd, Ord)]
enum Order {
    Field(u16),
    Extra(Vec<u8>),
}

/// A member being collected: its order key and its `key:value` bytes in the object's scratch.
struct Slot {
    order: Order,
    range: std::ops::Range<usize>,
    /// the first unhashable field inside this member (a duplicate key drops it with the member)
    unhashable: Option<String>,
}

impl Walk {
    fn enter(&mut self) -> CResult<()> {
        self.depth += 1;
        if self.depth > u32::from(MAX_DEPTH) {
            return Err(CanonError::Depth);
        }
        Ok(())
    }

    /// An object of `model`; a value that is no object is written generically (the decoder
    /// judges it).
    fn typed(
        &mut self,
        j: &mut Jiter<'_>,
        peek: Peek,
        model: &Model,
        out: &mut Vec<u8>,
    ) -> CResult<bool> {
        if peek != Peek::Object {
            return self.value(j, peek, out);
        }
        self.enter()?;
        let outer = self.unhashable.take();
        let mut scratch = Vec::new();
        let mut slots: Vec<Slot> = Vec::new();
        let mut key = j.known_object().map_err(json)?.map(str::to_owned);
        while let Some(name) = key {
            let peek = j.peek().map_err(json)?;
            let id = model.table.lookup(name.as_bytes());
            let order = match id {
                Some(id) => Order::Field(id),
                None => Order::Extra(name.clone().into_bytes()),
            };
            let start = scratch.len();
            let wire = id.map_or(name.as_str(), |id| model.table.wire(id));
            string::write_str(wire, &mut scratch);
            scratch.push(b':');
            let written = match id {
                // a tag is the class's own constant (its getter returns it): written below
                Some(id) if model.kind(id) == Some(Kind::Tag) && model.constant(id).is_some() => {
                    j.known_skip(peek).map_err(json)?;
                    false
                }
                Some(id) => {
                    let written = self.field(j, peek, model, id, &mut scratch)?;
                    let null =
                        model.bot_default(id).is_some() && (self.nested_nulls || self.depth == 1);
                    if !written && null {
                        scratch.extend_from_slice(b"null");
                    }
                    written || null
                }
                None => {
                    if matches!(peek, Peek::Array | Peek::Object) {
                        self.unhashable = Some(format!("{}.{name}", model.name));
                    }
                    self.value(j, peek, &mut scratch)?
                }
            };
            let unhashable = self.unhashable.take();
            slots.retain(|slot| slot.order != order);
            if written {
                slots.push(Slot {
                    order,
                    range: start..scratch.len(),
                    unhashable,
                });
            } else {
                scratch.truncate(start);
            }
            key = j.next_key().map_err(json)?.map(str::to_owned);
        }
        // a fixed value is written when the input has none (a tag: always, see above)
        for (id, value) in model.consts {
            if slots.iter().any(|slot| slot.order == Order::Field(*id)) {
                continue;
            }
            let start = scratch.len();
            string::write_str(model.table.wire(*id), &mut scratch);
            scratch.push(b':');
            scratch.extend_from_slice(value.as_bytes());
            slots.push(Slot {
                order: Order::Field(*id),
                range: start..scratch.len(),
                unhashable: None,
            });
        }
        self.unhashable = outer.or_else(|| slots.iter().find_map(|slot| slot.unhashable.clone()));
        slots.sort_by(|a, b| a.order.cmp(&b.order));
        out.push(b'{');
        for (index, slot) in slots.iter().enumerate() {
            if index > 0 {
                out.push(b',');
            }
            out.extend_from_slice(&scratch[slot.range.clone()]);
        }
        out.push(b'}');
        self.depth -= 1;
        Ok(true)
    }

    /// A known field's value. `false`: it is `null` (nothing written).
    fn field(
        &mut self,
        j: &mut Jiter<'_>,
        peek: Peek,
        model: &Model,
        id: u16,
        out: &mut Vec<u8>,
    ) -> CResult<bool> {
        let kind = model.table.fields.get(usize::from(id)).map(|f| f.kind);
        match (kind, model.kid(id)) {
            (Some(Kind::F64), _) if peek.is_num() => {
                let start = j.current_index();
                let value = j.known_float(peek).map_err(json)?;
                float(value, j.slice_to_current(start), out);
                Ok(true)
            }
            (Some(Kind::Object | Kind::Array), Some(kid)) => self.kid(j, peek, kid, out),
            _ => self.value(j, peek, out),
        }
    }

    fn kid(
        &mut self,
        j: &mut Jiter<'_>,
        peek: Peek,
        kid: &Kid,
        out: &mut Vec<u8>,
    ) -> CResult<bool> {
        match kid {
            Kid::Obj(model) => self.typed(j, peek, model, out),
            Kid::Union(union) => self.union(j, peek, union, out),
            Kid::List(inner) => {
                if peek != Peek::Array {
                    return self.value(j, peek, out);
                }
                self.enter()?;
                out.push(b'[');
                let mut next = j.known_array().map_err(json)?;
                let mut first = true;
                while let Some(peek) = next {
                    if !first {
                        out.push(b',');
                    }
                    first = false;
                    if !self.kid(j, peek, inner, out)? {
                        out.extend_from_slice(b"null");
                    }
                    next = j.array_step().map_err(json)?;
                }
                out.push(b']');
                self.depth -= 1;
                Ok(true)
            }
        }
    }

    /// A union member: the variant its key selects, else the value generically (an `Unknown…`
    /// member). The selector is compared in its canonical form, so the output selects the same
    /// variant again (an escaped tag the decoder reads as unknown is written unescaped).
    fn union(
        &mut self,
        j: &mut Jiter<'_>,
        peek: Peek,
        union: &UnionModel,
        out: &mut Vec<u8>,
    ) -> CResult<bool> {
        if peek != Peek::Object {
            return self.value(j, peek, out);
        }
        let start = j.current_index();
        j.known_skip(peek).map_err(json)?;
        let member = j.slice_to_current(start);
        let mut inner = Jiter::new(member);
        let peek = inner.peek().map_err(json)?;
        match union.pick(selector(member, union.key).as_deref()) {
            Some(model) => self.typed(&mut inner, peek, model, out),
            None => self.value(&mut inner, peek, out),
        }
    }

    /// Any JSON value, canonically. `false`: it is `null`.
    fn value(&mut self, j: &mut Jiter<'_>, peek: Peek, out: &mut Vec<u8>) -> CResult<bool> {
        match peek {
            Peek::Null => {
                j.known_null().map_err(json)?;
                return Ok(false);
            }
            Peek::True | Peek::False => {
                let value = j.known_bool(peek).map_err(json)?;
                out.extend_from_slice(if value { b"true" } else { b"false" });
            }
            Peek::String => string::write_str(j.known_str().map_err(json)?, out),
            Peek::Array => {
                self.enter()?;
                out.push(b'[');
                let mut next = j.known_array().map_err(json)?;
                let mut first = true;
                while let Some(peek) = next {
                    if !first {
                        out.push(b',');
                    }
                    first = false;
                    if !self.value(j, peek, out)? {
                        out.extend_from_slice(b"null");
                    }
                    next = j.array_step().map_err(json)?;
                }
                out.push(b']');
                self.depth -= 1;
            }
            Peek::Object => {
                self.enter()?;
                let mut scratch = Vec::new();
                let mut slots: Vec<Slot> = Vec::new();
                let mut key = j.known_object().map_err(json)?.map(str::to_owned);
                while let Some(name) = key {
                    let peek = j.peek().map_err(json)?;
                    let start = scratch.len();
                    string::write_str(&name, &mut scratch);
                    scratch.push(b':');
                    let order = Order::Extra(name.into_bytes());
                    let written = self.value(j, peek, &mut scratch)?;
                    slots.retain(|slot| slot.order != order);
                    if written {
                        slots.push(Slot {
                            order,
                            range: start..scratch.len(),
                            unhashable: None,
                        });
                    } else {
                        scratch.truncate(start);
                    }
                    key = j.next_key().map_err(json)?.map(str::to_owned);
                }
                slots.sort_by(|a, b| a.order.cmp(&b.order));
                out.push(b'{');
                for (index, slot) in slots.iter().enumerate() {
                    if index > 0 {
                        out.push(b',');
                    }
                    out.extend_from_slice(&scratch[slot.range.clone()]);
                }
                out.push(b'}');
                self.depth -= 1;
            }
            _ => {
                let start = j.current_index();
                match j.known_number(peek).map_err(json)? {
                    NumberAny::Int(NumberInt::Int(value)) => {
                        let _ = write!(out, "{value}");
                    }
                    NumberAny::Int(NumberInt::BigInt(value)) => {
                        let _ = write!(out, "{value}");
                    }
                    NumberAny::Float(value) => float(value, j.slice_to_current(start), out),
                }
            }
        }
        Ok(true)
    }
}

/// A float as `repr(float)`; one past the `f64` range (`1e400`) keeps its text, which is valid
/// JSON where `Infinity` is not.
fn float(value: f64, text: &[u8], out: &mut Vec<u8>) {
    if value.is_finite() {
        number::write_float(value, out);
    } else {
        out.extend_from_slice(text);
    }
}

/// The canonical form of the top-level scalar `key` of the JSON object `member`: the union
/// selector (and a fixed value) as the walk writes it, so its output selects the same variant.
pub(crate) fn selector(member: &[u8], key: &str) -> Option<Vec<u8>> {
    let raw = probe(member, key)?;
    let mut walk = Walk {
        unhashable: None,
        depth: 0,
        nested_nulls: true,
    };
    let mut scalar = Jiter::new(raw);
    let mut canonical = Vec::new();
    let peek = scalar.peek().ok()?;
    walk.value(&mut scalar, peek, &mut canonical).ok()?;
    Some(canonical)
}

/// The raw value of `key` among the top-level members of the JSON object `member` (the union
/// selector, compared raw as the decoder does). The last occurrence wins.
pub(crate) fn probe<'a>(member: &'a [u8], key: &str) -> Option<&'a [u8]> {
    let mut j = Jiter::new(member);
    let mut found = None;
    let mut name = j.next_object().ok()?.map(|k| k == key);
    while let Some(matches) = name {
        let peek = j.peek().ok()?;
        let start = j.current_index();
        j.known_skip(peek).ok()?;
        if matches {
            found = Some(j.slice_to_current(start));
        }
        name = j.next_key().ok()?.map(|k| k == key);
    }
    found
}

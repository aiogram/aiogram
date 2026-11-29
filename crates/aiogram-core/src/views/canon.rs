//! Canonical `to_json()` bytes (B-06, D93, D108): one table-driven walk over JSON bytes.
//!
//! - Known fields come in table order under their wire names (`from_user` → `from`), then
//!   extras sorted by key. Object keys inside opaque / extra values are sorted too.
//! - No `null` member anywhere (array elements are kept). Duplicate keys: the last one wins,
//!   as the decoder decides.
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
    let mut walk = Walk {
        unhashable: None,
        depth: 0,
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
                Some(id) if model.constant(id).is_some() => {
                    j.known_skip(peek).map_err(json)?;
                    false // written below, from the model
                }
                Some(id) => self.field(j, peek, model, id, &mut scratch)?,
                None => {
                    if matches!(peek, Peek::Array | Peek::Object) && self.unhashable.is_none() {
                        self.unhashable = Some(format!("{}.{name}", model.name));
                    }
                    self.value(j, peek, &mut scratch)?
                }
            };
            slots.retain(|slot| slot.order != order);
            if written {
                slots.push(Slot {
                    order,
                    range: start..scratch.len(),
                });
            } else {
                scratch.truncate(start);
            }
            key = j.next_key().map_err(json)?.map(str::to_owned);
        }
        for (id, value) in model.consts {
            let start = scratch.len();
            string::write_str(model.table.wire(*id), &mut scratch);
            scratch.push(b':');
            scratch.extend_from_slice(value.as_bytes());
            slots.push(Slot {
                order: Order::Field(*id),
                range: start..scratch.len(),
            });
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
        Ok(true)
    }

    /// A known field's value. `false`: it is `null` (unset).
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
                let value = j.known_float(peek).map_err(json)?;
                number::write_float(value, out);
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

    /// A union member: the variant its key selects (as the decoder does, on the raw value),
    /// else the value generically (an `Unknown…` member).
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
        match union.pick(probe(member, union.key)) {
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
            _ => match j.known_number(peek).map_err(json)? {
                NumberAny::Int(NumberInt::Int(value)) => {
                    let _ = write!(out, "{value}");
                }
                NumberAny::Int(NumberInt::BigInt(value)) => {
                    let _ = write!(out, "{value}");
                }
                NumberAny::Float(value) => number::write_float(value, out),
            },
        }
        Ok(true)
    }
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

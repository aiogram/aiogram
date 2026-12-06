//! Python values → JSON for a [`Model`] (B-06): the constructor, `from_dict` and `replace`.
//!
//! The output goes through [`canon`] and then the B-03 decoder, which is the one validation
//! core (R06: no dict is built). Python-value aware (D87, B17 as revised by PD-11):
//! - an aiogram instance of the field's class (or of a union member) is written as its
//!   canonical bytes, and remembered for seeding (D53);
//! - a `dict` is written through the child type's model, so `from_user` works at every level;
//! - `datetime` → `round(dt.timestamp())` (naive = local time, half-even, as 3.x); a fractional
//!   number in a date field rounds half-even; `timedelta` in a date field is a `TypeError`
//!   (plan answer 8: method parameters are B-09's);
//! - an explicit `Default(...)` is unset (plan answer 15), and so is `None`, except on a field
//!   with a bot default ([`Model::bot_defaults`]): there `None` is an explicit `null`, which
//!   cancels the bot default (3.x keeps `None` apart from `Default(...)`);
//! - extras must be JSON-shaped (`str` / `int` / `float` / `bool` / `None` / `list` / `dict`),
//!   at most 128 levels deep (`ValueError`), else `TypeError` naming the key.

use std::sync::Arc;

use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{
    PyBool, PyDateTime, PyDelta, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple, PyType,
};

use super::canon;
use super::model::{Kid, Model, TelegramObject, canonical, canonical_doc, state, value_error};
use super::node::Doc;
use crate::conv::native::{number, string};
use crate::conv::scalars;
use crate::decode::{Kind, MAX_DEPTH};

/// Reserved names (D109): exact names, not prefixes.
const RESERVED: &[&str] = &[
    "as_",
    "bot",
    "from_dict",
    "from_json",
    "model_copy",
    "model_dump",
    "model_dump_json",
    "model_extra",
    "model_fields",
    "model_validate",
    "model_validate_json",
    "raw",
    "raw_json",
    "replace",
    "to_dict",
    "to_json",
];

/// A built document and the instances passed per field, for seeding.
pub(crate) struct Built<'py> {
    pub(crate) doc: Arc<Doc>,
    pub(crate) seeds: Vec<(u16, Bound<'py, PyAny>)>,
}

/// `base` (canonical bytes of the object being replaced, if any) with `changes` applied, as a
/// canonical document. `reserved`: a reserved name that is no field is a `TypeError` (the
/// constructor and `replace`; `from_dict` takes wire data, where such a key is an extra).
pub(crate) fn build<'py>(
    py: Python<'py>,
    model: &'static Model,
    base: Option<&[u8]>,
    changes: Option<&Bound<'py, PyDict>>,
    reserved: bool,
) -> PyResult<Built<'py>> {
    // (field id or extra key, JSON value)
    let mut members: Vec<(Result<u16, String>, Vec<u8>)> = Vec::new();
    if let Some(base) = base {
        for member in canon::members(model, base).map_err(value_error)? {
            let key = member.id.ok_or(member.key);
            members.push((key, base[member.value].to_vec()));
        }
    }
    let mut seeds = Vec::new();
    for (key, value) in changes.into_iter().flat_map(|d| d.iter()) {
        let key = key
            .cast::<PyString>()
            .map_err(|_| PyTypeError::new_err(format!("{}: keys must be str", model.name)))?
            .to_str()?
            .to_owned();
        let id = model.table.lookup(key.as_bytes());
        if id.is_none() && reserved && RESERVED.contains(&key.as_str()) {
            return Err(PyTypeError::new_err(format!(
                "{}: '{key}' is a reserved name, not a field (D109)",
                model.name
            )));
        }
        let slot = id.ok_or_else(|| key.clone());
        members.retain(|(k, _)| *k != slot);
        // the last of `from` / `from_user` wins, for the seed as for the bytes
        seeds.retain(|(seeded, _)| Some(*seeded) != id);
        if value.is_none() && id.is_some_and(|id| model.bot_default(id).is_some()) {
            members.push((slot, b"null".to_vec()));
            continue;
        }
        if value.is_none() || is_default(py, &value)? {
            continue;
        }
        let mut out = Vec::new();
        let label = format!("{}.{key}", model.name);
        match id {
            Some(id) => {
                let mut found = false;
                field(model, id, &value, &mut out, &label, &mut found)?;
                if let Some(constant) = model.constant(id)
                    && out != constant.as_bytes()
                {
                    return Err(PyValueError::new_err(format!("{label} must be {constant}")));
                }
                if found {
                    seeds.push((id, value));
                }
            }
            None => extra(&value, &mut out, &label)?,
        }
        members.push((slot, out));
    }
    let mut json = Vec::with_capacity(members.iter().map(|(_, v)| v.len() + 16).sum());
    json.push(b'{');
    for (index, (key, value)) in members.iter().enumerate() {
        if index > 0 {
            json.push(b',');
        }
        match key {
            Ok(id) => string::write_str(model.table.wire(*id), &mut json),
            Err(key) => string::write_str(key, &mut json),
        }
        json.push(b':');
        json.extend_from_slice(value);
    }
    json.push(b'}');
    let (bytes, _) = canon::canonical(model, &json).map_err(value_error)?;
    Ok(Built {
        doc: canonical_doc(model, bytes)?,
        seeds,
    })
}

/// An extra (D87): JSON-shaped, else `TypeError`.
fn extra(value: &Bound<'_, PyAny>, out: &mut Vec<u8>, label: &str) -> PyResult<()> {
    if write_json(value, out, 0, label)? {
        return Ok(());
    }
    Err(not_json(label, value))
}

fn not_json(label: &str, value: &Bound<'_, PyAny>) -> PyErr {
    let name = value
        .get_type()
        .name()
        .map_or_else(|_| "?".to_owned(), |n| n.to_string());
    PyTypeError::new_err(format!(
        "{label}: {name} is not JSON-shaped (str / int / float / bool / None / list / dict)"
    ))
}

/// The value of known field `id`.
fn field(
    model: &Model,
    id: u16,
    value: &Bound<'_, PyAny>,
    out: &mut Vec<u8>,
    label: &str,
    found: &mut bool,
) -> PyResult<()> {
    match (model.kind(id), model.kid(id)) {
        (Some(Kind::Object | Kind::Array), Some(kid)) => {
            self::kid(kid, value, out, label, found, 0)
        }
        (Some(Kind::UnixTime), _) => time(value, out, label),
        _ => extra(value, out, label),
    }
}

fn kid(
    kid: &Kid,
    value: &Bound<'_, PyAny>,
    out: &mut Vec<u8>,
    label: &str,
    found: &mut bool,
    depth: u32,
) -> PyResult<()> {
    if depth > u32::from(MAX_DEPTH) {
        return Err(PyValueError::new_err(format!(
            "{label}: nesting deeper than {MAX_DEPTH} levels"
        )));
    }
    if value.is_instance_of::<TelegramObject>() {
        let (model, view) = state(value)
            .ok_or_else(|| PyTypeError::new_err(format!("{label}: not a concrete type")))?;
        let accepted = match kid {
            Kid::Obj(expected) => std::ptr::eq(model, *expected),
            Kid::Union(union) => union.has(model),
            Kid::List(_) => false,
        };
        if !accepted {
            return Err(PyTypeError::new_err(format!(
                "{label}: expected {}, got {}",
                kid_name(kid),
                model.name
            )));
        }
        let bytes = canonical(model, view)?;
        if let Kid::Union(union) = kid {
            // the document's decoder picks the member from these bytes (`date: 0` is inaccessible)
            let picked = union.pick(canon::selector(&bytes, union.key).as_deref());
            if !picked.is_some_and(|m| std::ptr::eq(m, model)) {
                return Err(PyValueError::new_err(format!(
                    "{label}: this {} reads as {} in a {}",
                    model.name,
                    picked.map_or("an unknown member", |m| m.name),
                    union.name
                )));
            }
        }
        out.extend_from_slice(&bytes);
        *found = true;
        return Ok(());
    }
    match kid {
        Kid::Obj(model) => {
            if let Ok(dict) = value.cast::<PyDict>() {
                return object(model, dict, out, label, depth + 1);
            }
        }
        Kid::Union(union) => {
            if let Ok(dict) = value.cast::<PyDict>() {
                let selector = match dict.get_item(union.key)? {
                    Some(v) if !v.is_none() => {
                        let mut raw = Vec::new();
                        write_json(&v, &mut raw, depth + 1, label)?.then_some(raw)
                    }
                    _ => None,
                };
                if let Some(model) = union.pick(selector.as_deref()) {
                    // the selector as written (a date rounds): it must pick the same member
                    let mut written = Vec::new();
                    object(model, dict, &mut written, label, depth + 1)?;
                    let again = union.pick(canon::selector(&written, union.key).as_deref());
                    if !again.is_some_and(|m| std::ptr::eq(m, model)) {
                        return Err(PyValueError::new_err(format!(
                            "{label}: this {} reads as {} in a {}",
                            model.name,
                            again.map_or("an unknown member", |m| m.name),
                            union.name
                        )));
                    }
                    out.extend_from_slice(&written);
                    return Ok(());
                }
            }
        }
        Kid::List(inner) => {
            if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
                out.push(b'[');
                for (index, item) in value.try_iter()?.enumerate() {
                    if index > 0 {
                        out.push(b',');
                    }
                    self::kid(
                        inner,
                        &item?,
                        out,
                        &format!("{label}[{index}]"),
                        found,
                        depth + 1,
                    )?;
                }
                out.push(b']');
                return Ok(());
            }
        }
    }
    // anything else is written as is: the decoder rejects a wrong shape (`ValueError`)
    extra(value, out, label)
}

fn kid_name(kid: &Kid) -> &'static str {
    match kid {
        Kid::Obj(model) => model.name,
        Kid::Union(union) => union.name,
        Kid::List(inner) => kid_name(inner),
    }
}

/// A `dict` for an object of `model` (from `from_dict` or a nested constructor value).
fn object(
    model: &Model,
    dict: &Bound<'_, PyDict>,
    out: &mut Vec<u8>,
    label: &str,
    depth: u32,
) -> PyResult<()> {
    out.push(b'{');
    let mut first = true;
    for (key, value) in dict.iter() {
        let key = key
            .cast::<PyString>()
            .map_err(|_| PyTypeError::new_err(format!("{label}: keys must be str")))?
            .to_str()?
            .to_owned();
        let id = model.table.lookup(key.as_bytes());
        let null = value.is_none() && id.is_some_and(|id| model.bot_default(id).is_some());
        if !null && (value.is_none() || is_default(dict.py(), &value)?) {
            continue;
        }
        if !first {
            out.push(b',');
        }
        first = false;
        string::write_str(id.map_or(key.as_str(), |id| model.table.wire(id)), out);
        out.push(b':');
        let label = format!("{label}.{key}");
        match id {
            Some(_) if null => out.extend_from_slice(b"null"),
            Some(id) => match (model.kind(id), model.kid(id)) {
                (Some(Kind::Object | Kind::Array), Some(k)) => {
                    kid(k, &value, out, &label, &mut false, depth)?;
                }
                (Some(Kind::UnixTime), _) => time(&value, out, &label)?,
                _ => extra(&value, out, &label)?,
            },
            None => extra(&value, out, &label)?,
        }
    }
    out.push(b'}');
    Ok(())
}

/// A date field: `datetime`, `int`, or a fractional number rounded half-even.
fn time(value: &Bound<'_, PyAny>, out: &mut Vec<u8>, label: &str) -> PyResult<()> {
    if value.is_instance_of::<PyDelta>() {
        return Err(PyTypeError::new_err(format!(
            "{label}: timedelta is accepted by method parameters only (PD-11), not by a type"
        )));
    }
    let seconds = if value.is_instance_of::<PyDateTime>() {
        value
            .call_method0(pyo3::intern!(value.py(), "timestamp"))?
            .extract::<f64>()?
    } else if value.is_instance_of::<PyFloat>() {
        value.extract::<f64>()?
    } else {
        return extra(value, out, label);
    };
    write_seconds(seconds, out, label)
}

/// `round(seconds)` half-even as a JSON integer (B17), `ValueError` outside the `i64` range.
pub(crate) fn write_seconds(seconds: f64, out: &mut Vec<u8>, label: &str) -> PyResult<()> {
    let rounded = seconds.round_ties_even();
    // `i64` range (exclusive bound: 2**63 is exact in a float)
    #[allow(clippy::cast_precision_loss)]
    if !rounded.is_finite() || rounded.abs() >= i64::MAX as f64 {
        return Err(PyValueError::new_err(format!(
            "{label}: {seconds} is out of range"
        )));
    }
    #[allow(clippy::cast_possible_truncation)] // checked just above
    let _ = std::io::Write::write_fmt(out, format_args!("{}", rounded as i64));
    Ok(())
}

/// JSON of a JSON-shaped value; `false`: it is not JSON-shaped. Depth past 128: `ValueError`.
pub(crate) fn write_json(
    value: &Bound<'_, PyAny>,
    out: &mut Vec<u8>,
    depth: u32,
    label: &str,
) -> PyResult<bool> {
    if depth > u32::from(MAX_DEPTH) {
        return Err(PyValueError::new_err(format!(
            "nesting deeper than {MAX_DEPTH} levels"
        )));
    }
    if value.is_none() {
        out.extend_from_slice(b"null");
    } else if let Ok(text) = value.cast::<PyString>() {
        string::write_str(text.to_str()?, out);
    } else if let Ok(flag) = value.cast::<PyBool>() {
        out.extend_from_slice(if flag.is_true() { b"true" } else { b"false" });
    } else if value.is_instance_of::<PyInt>() {
        scalars::write_int(value, out)?;
    } else if value.is_instance_of::<PyFloat>() {
        let number = value.extract::<f64>()?;
        if !number.is_finite() {
            return Err(PyValueError::new_err(format!(
                "{label}: {number} is not JSON"
            )));
        }
        number::write_float(number, out);
    } else if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
        out.push(b'[');
        for (index, item) in value.try_iter()?.enumerate() {
            if index > 0 {
                out.push(b',');
            }
            if !write_json(&item?, out, depth + 1, label)? {
                return Ok(false);
            }
        }
        out.push(b']');
    } else if let Ok(dict) = value.cast::<PyDict>() {
        out.push(b'{');
        for (index, (key, item)) in dict.iter().enumerate() {
            let Ok(key) = key.cast::<PyString>() else {
                return Ok(false);
            };
            if index > 0 {
                out.push(b',');
            }
            string::write_str(key.to_str()?, out);
            out.push(b':');
            if !write_json(&item, out, depth + 1, label)? {
                return Ok(false);
            }
        }
        out.push(b'}');
    } else {
        return Ok(false);
    }
    Ok(true)
}

static DEFAULT: PyOnceLock<Py<PyType>> = PyOnceLock::new();

/// `aiogram.client.default.Default`: a bot-level default, resolved by the encoder (B-09).
pub(crate) fn default_class(py: Python<'_>) -> PyResult<&Bound<'_, PyType>> {
    // a failed import is not cached: `aiogram` may still be importing
    DEFAULT
        .get_or_try_init(py, || {
            py.import("aiogram.client.default")?
                .getattr("Default")?
                .cast_into::<PyType>()
                .map(Bound::unbind)
                .map_err(PyErr::from)
        })
        .map(|class| class.bind(py))
}

pub(crate) fn is_default(py: Python<'_>, value: &Bound<'_, PyAny>) -> PyResult<bool> {
    match default_class(py) {
        Ok(class) => value.is_instance(class),
        Err(_) => Ok(false),
    }
}

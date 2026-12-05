//! The request encoder (B-09, 05 §2.1): `aiogram._core.encoder` (stub: `aiogram/_core/encoder.pyi`).
//!
//! `encode(method, defaults)` walks the method's Rust struct in table order (no `model_dump`,
//! no Python recursion) and returns `JsonBody` when no `InputFile` is met, else `Multipart`
//! (fields + `(attach name, InputFile)` pairs). Values go through the shared [`value`] writer;
//! `Default(...)` resolves against a [`Defaults`] snapshot built once per bot.
//!
//! Lazy text (D117): a display field holding a render object is rendered first, exactly once per
//! call, through `render(obj)` (D-10's hook) or `obj.__aiogram_render__(None)`, and its text and
//! entities are used together. Nothing here holds a Rust lock: the method struct is immutable
//! and its values are owned references, so the render code may decode, encode or build methods.

mod defaults;
mod value;

use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit, intern};

pub(crate) use defaults::Defaults;
use value::{Resolve, Writer};

use crate::conv::native::string;
use crate::methods::{MethodTable, P, data_of};
use crate::views::encode::is_default;

/// A request body with no files: `application/json`.
#[pyclass(frozen, module = "aiogram._core.encoder")]
pub(crate) struct JsonBody {
    #[pyo3(get)]
    data: Py<PyBytes>,
}

/// A request body with files: the form fields (`str` each) and the files by attach name.
#[pyclass(frozen, module = "aiogram._core.encoder")]
pub(crate) struct Multipart {
    #[pyo3(get)]
    fields: Py<PyTuple>,
    #[pyo3(get)]
    files: Py<PyTuple>,
}

#[pymethods]
impl Multipart {
    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        visit.call(&self.fields)?;
        visit.call(&self.files)
    }
}

/// A lazy display value after its one render: the text, and the entities it brought.
struct Rendered<'py> {
    index: usize,
    text: Bound<'py, PyString>,
    entities: Option<Bound<'py, PyAny>>,
}

/// The request body of `method`.
#[pyfunction]
#[pyo3(signature = (method, defaults = None, *, render = None, now = None))]
fn encode<'py>(
    py: Python<'py>,
    method: &Bound<'py, PyAny>,
    defaults: Option<PyRef<'py, Defaults>>,
    render: Option<Bound<'py, PyAny>>,
    now: Option<f64>,
) -> PyResult<Bound<'py, PyAny>> {
    let data = data_of(method).ok_or_else(|| {
        PyTypeError::new_err(format!(
            "encode() takes a method object, got {}",
            method
                .get_type()
                .name()
                .map_or_else(|_| "?".to_owned(), |n| n.to_string())
        ))
    })?;
    let table = data.table;
    let values: Vec<Option<Bound<'py, PyAny>>> = data
        .values
        .iter()
        .map(|v| v.as_ref().map(|v| v.bind(py).clone()))
        .collect();
    let rendered = render_lazy(table, &values, render.as_ref())?;
    // with rendered entities: the entities slot is theirs and a `Default` parse_mode is dropped
    let entities = table.index("entities");
    let parse_mode = table.index("parse_mode");
    if let Some(Rendered {
        entities: Some(_), ..
    }) = &rendered
    {
        for slot in [entities, parse_mode].into_iter().flatten() {
            if let Some(value) = &values[slot]
                && !value.is_none()
                && !is_default(py, value)?
            {
                return Err(PyValueError::new_err(format!(
                    "{}: {} can't be set next to a lazy text that renders its own entities (D117)",
                    table.class, table.params[slot].name
                )));
            }
        }
    }

    let mut writer = Writer {
        resolve: Resolve::Snapshot(defaults.as_deref()),
        now,
        files: Vec::new(),
    };
    let mut out = Vec::with_capacity(256);
    out.push(b'{');
    // (name, value range in `out`, a JSON part in multipart)
    let mut parts: Vec<(&str, std::ops::Range<usize>, bool)> = Vec::new();
    for (index, p) in table.params.iter().enumerate() {
        let mut value = values[index].clone();
        if let Some(r) = &rendered
            && r.entities.is_some()
        {
            if Some(index) == entities {
                value.clone_from(&r.entities);
            } else if Some(index) == parse_mode {
                continue;
            }
        }
        let Some(value) = value else { continue };
        let mark = out.len();
        if !parts.is_empty() {
            out.push(b',');
        }
        string::write_str(p.name, &mut out);
        out.push(b':');
        let start = out.len();
        let written = match (&rendered, &p.kind) {
            (Some(r), _) if r.index == index => {
                string::write_str(r.text.to_str()?, &mut out);
                true
            }
            (_, P::Time) if !value.is_none() => {
                writer.time(&value, &mut out)?;
                true
            }
            _ => writer.value(&value, &mut out, 0)?,
        };
        if written {
            parts.push((p.name, start..out.len(), p.json));
        } else {
            out.truncate(mark);
        }
    }
    for (name, value) in &data.extras {
        let mark = out.len();
        if !parts.is_empty() {
            out.push(b',');
        }
        string::write_str(name, &mut out);
        out.push(b':');
        let start = out.len();
        if writer.value(value.bind(py), &mut out, 0)? {
            parts.push((name, start..out.len(), false));
        } else {
            out.truncate(mark);
        }
    }
    out.push(b'}');

    if writer.files.is_empty() {
        let body = JsonBody {
            data: PyBytes::new(py, &out).unbind(),
        };
        return Ok(Bound::new(py, body)?.into_any());
    }
    let fields = parts
        .into_iter()
        .map(|(name, range, json)| {
            let part = &out[range];
            // a string value of a plain part goes as the text itself, as 3.x builds the form
            let text = match (json, part.first()) {
                (false, Some(b'"')) => jiter::Jiter::new(part)
                    .next_str()
                    .map(str::to_owned)
                    .map_err(|e| PyValueError::new_err(e.to_string()))?,
                _ => String::from_utf8_lossy(part).into_owned(),
            };
            PyTuple::new(py, [name, text.as_str()])
        })
        .collect::<PyResult<Vec<_>>>()?;
    let files = writer
        .files
        .into_iter()
        .map(|(name, file)| PyTuple::new(py, [PyString::new(py, &name).into_any(), file]))
        .collect::<PyResult<Vec<_>>>()?;
    let body = Multipart {
        fields: PyTuple::new(py, fields)?.unbind(),
        files: PyTuple::new(py, files)?.unbind(),
    };
    Ok(Bound::new(py, body)?.into_any())
}

/// Renders the lazy display value of `values`, if any: one call, with no Rust lock held.
fn render_lazy<'py>(
    table: &MethodTable,
    values: &[Option<Bound<'py, PyAny>>],
    render: Option<&Bound<'py, PyAny>>,
) -> PyResult<Option<Rendered<'py>>> {
    // ponytail: one display field per method in the spike set (`text`); C-20 lists them all
    let Some((index, lazy)) = table.params.iter().enumerate().find_map(|(i, p)| {
        let value = values[i].as_ref()?;
        (matches!(p.kind, P::Display) && !value.is_none() && !value.is_instance_of::<PyString>())
            .then_some((i, value))
    }) else {
        return Ok(None);
    };
    let py = lazy.py();
    let result = match render {
        Some(render) => render.call1((lazy,))?,
        None => lazy.call_method1(intern!(py, "__aiogram_render__"), (py.None(),))?,
    };
    let label = format!("{}.{}", table.class, table.params[index].name);
    let bad = || {
        PyTypeError::new_err(format!(
            "{label}: render must return (str, entities | None)"
        ))
    };
    let pair = result.cast::<PyTuple>().map_err(|_| bad())?;
    if pair.len() != 2 {
        return Err(bad());
    }
    let text = pair
        .get_item(0)?
        .cast_into::<PyString>()
        .map_err(|_| bad())?;
    let entities = pair.get_item(1)?;
    let entities = if entities.is_none() {
        None
    } else if entities.is_instance_of::<PyList>() || entities.is_instance_of::<PyTuple>() {
        Some(entities)
    } else {
        return Err(bad());
    };
    Ok(Some(Rendered {
        index,
        text,
        entities,
    }))
}

/// Fills `aiogram._core.encoder`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Defaults>()?;
    m.add_class::<JsonBody>()?;
    m.add_class::<Multipart>()?;
    m.add_function(wrap_pyfunction!(encode, m)?)
}

//! Bot API method classes (B-09, 01 §3.3): `aiogram._core.methods` (stub:
//! `aiogram/_core/methods.pyi`).
//!
//! A method is data: a [`MethodTable`] (wire names, kinds, `Default` names, the multipart
//! encoding map) in `crate::generated::methods` (emitted shape, PD-30, C-20's golden) and one
//! [`method!`] call there, which builds the frozen pyclass around a [`MethodData`]. The
//! constructor validates every keyword argument here, in Rust (D100: keyword-only); the encoder
//! (`crate::encoder`) walks the result.
//!
//! - A parameter whose type is outside the spike set takes a generic value (D97): builtins,
//!   wire-shaped dicts, `to_dict()` objects, `InputFile`, `datetime` / `timedelta`, views.
//! - An unknown keyword is forwarded when it is JSON-shaped (D87, D99), with one
//!   `AiogramUnknownParameterWarning` per `(method, name)`.
//! - An unset parameter with a bot-level default holds the `Default(name)` sentinel.
//!
//! Not wired into `aiogram.methods` (PD-03): the classes only claim that module.

use std::collections::BTreeSet;
use std::ffi::CString;
use std::sync::{Mutex, PoisonError};

use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{
    PyBool, PyDateTime, PyDelta, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple, PyType,
};
use pyo3::{PyTraverseError, PyVisit, intern};

use crate::decode::MAX_DEPTH;
use crate::generated::methods::SendMessage;
use crate::views::encode::{default_class, is_default, write_json};
use crate::views::model::{Model, TelegramObject, state};

/// What a parameter accepts (and how the encoder writes it).
pub(crate) enum P {
    Str,
    /// an `int`, not a `bool`
    Int,
    Bool,
    /// `int | str` (Bot API `ChatId`)
    ChatId,
    /// a display-text field (`display.toml`): a `str`, or a lazy object rendered at encode time
    /// (`__aiogram_render__`, D117)
    Display,
    /// a Bot API DateTime: `int`, a `float` (rounded half-even), `datetime`, `timedelta` (PD-11)
    Time,
    /// a spike type: its view, or a wire-shaped `dict` (built into the view once)
    Obj(&'static Model),
    /// an array of a spike type: a list / tuple of views or dicts, kept as a tuple of views
    List(&'static Model),
    /// a union with one spike member (`reply_markup`): that member's view (or a dict holding
    /// its `key`), else a generic value for the other members
    Union(&'static Model, &'static str),
    /// a type outside the spike set (D97)
    Generic,
}

/// One parameter, as `crate::generated::methods` emits it.
pub(crate) struct Param {
    /// the wire name, which is also the Python name (no method parameter is renamed)
    pub(crate) name: &'static str,
    pub(crate) kind: P,
    pub(crate) required: bool,
    /// the bot-level default (`defaults.toml`): unset means `Default(name)`
    pub(crate) default: Option<&'static str>,
    /// a JSON part in a multipart body (the schema's `encoding` map); else a `str` value goes
    /// as plain text
    pub(crate) json: bool,
}

impl Param {
    /// The rest of a `Param` literal: optional, no default, a plain multipart part.
    pub(crate) const OPTIONAL: Self = Self {
        name: "",
        kind: P::Generic,
        required: false,
        default: None,
        json: false,
    };
}

pub(crate) struct MethodTable {
    /// `sendMessage`: the URL path and `__api_method__`
    pub(crate) api: &'static str,
    /// the Python class name, for messages
    pub(crate) class: &'static str,
    pub(crate) params: &'static [Param],
}

impl MethodTable {
    pub(crate) fn index(&self, name: &str) -> Option<usize> {
        self.params.iter().position(|p| p.name == name)
    }
}

/// The validated arguments of one method object. Immutable: the encoder only reads it, so it
/// needs no lock while it calls back into Python (06 §3).
pub(crate) struct MethodData {
    pub(crate) table: &'static MethodTable,
    /// one slot per parameter: `None` unset, else the accepted object (Python `None` included,
    /// which drops a bot default as in 3.x)
    pub(crate) values: Box<[Option<Py<PyAny>>]>,
    /// unknown keywords, forwarded as they are (D99)
    pub(crate) extras: Box<[(String, Py<PyAny>)]>,
}

impl MethodData {
    pub(crate) fn new(
        py: Python<'_>,
        table: &'static MethodTable,
        kwargs: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<Self> {
        let mut values: Vec<Option<Py<PyAny>>> = table.params.iter().map(|_| None).collect();
        let mut extras = Vec::new();
        for (key, value) in kwargs.into_iter().flat_map(|d| d.iter()) {
            let key = key
                .cast::<PyString>()
                .map_err(|_| PyTypeError::new_err(format!("{}: keys must be str", table.class)))?
                .to_str()?
                .to_owned();
            match table.index(&key) {
                Some(i) => values[i] = Some(accept(table, &table.params[i], value)?.unbind()),
                None => {
                    let label = format!("{}.{key}", table.class);
                    if !write_json(&value, &mut Vec::new(), 0, &label)? {
                        return Err(PyTypeError::new_err(format!(
                            "{label}: unknown parameters must be JSON-shaped \
                             (str / int / float / bool / None / list / dict) (D99)"
                        )));
                    }
                    extras.push((key, value.unbind()));
                }
            }
        }
        for (slot, p) in values.iter_mut().zip(table.params) {
            if p.required && slot.as_ref().is_none_or(|v| v.is_none(py)) {
                return Err(PyTypeError::new_err(format!(
                    "{}: missing required keyword argument '{}'",
                    table.class, p.name
                )));
            }
            if let (None, Some(name)) = (&slot, p.default) {
                *slot = Some(default_sentinel(py, name)?.unbind());
            }
        }
        // last: a failed call never marks a name as warned about
        for (key, _) in &extras {
            warn_unknown(py, table, key)?;
        }
        Ok(Self {
            table,
            values: values.into(),
            extras: extras.into(),
        })
    }

    /// Parameter `i` as a getter returns it.
    pub(crate) fn get(&self, py: Python<'_>, i: usize) -> Py<PyAny> {
        match &self.values[i] {
            Some(value) => value.clone_ref(py),
            None => py.None(),
        }
    }

    pub(crate) fn traverse(&self, visit: &PyVisit<'_>) -> Result<(), PyTraverseError> {
        for value in self.values.iter().flatten() {
            visit.call(value)?;
        }
        for (_, value) in &self.extras {
            visit.call(value)?;
        }
        Ok(())
    }
}

/// `value` for parameter `p`, as stored: a dict for a spike type becomes its view.
fn accept<'py>(
    table: &MethodTable,
    p: &Param,
    value: Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyAny>> {
    let py = value.py();
    if value.is_none() || (p.default.is_some() && is_default(py, &value)?) {
        return Ok(value);
    }
    let int = || value.is_instance_of::<PyInt>() && !value.is_instance_of::<PyBool>();
    let ok = match p.kind {
        P::Str => value.is_instance_of::<PyString>(),
        P::Int => int(),
        P::Bool => value.is_instance_of::<PyBool>(),
        P::ChatId => int() || value.is_instance_of::<PyString>(),
        P::Display => {
            value.is_instance_of::<PyString>()
                || value.hasattr(intern!(py, "__aiogram_render__"))?
        }
        P::Time => {
            int()
                || value.is_instance_of::<PyFloat>()
                || value.is_instance_of::<PyDateTime>()
                || value.is_instance_of::<PyDelta>()
        }
        P::Obj(model) => return obj(table, p, model, value),
        P::List(model) => {
            if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
                let items = value
                    .try_iter()?
                    .map(|item| obj(table, p, model, item?))
                    .collect::<PyResult<Vec<_>>>()?;
                return Ok(PyTuple::new(py, items)?.into_any());
            }
            false
        }
        P::Union(model, key) => {
            if is_view_of(&value, model) {
                return Ok(value);
            }
            if let Ok(dict) = value.cast::<PyDict>()
                && dict.contains(key)?
            {
                return obj(table, p, model, value);
            }
            if value.is_instance_of::<TelegramObject>() {
                false // a view of another type: the other members are not spike types
            } else {
                check_generic(&value, 0)
            }
        }
        P::Generic => check_generic(&value, 0),
    };
    if ok {
        Ok(value)
    } else {
        Err(wrong(table, p, &value))
    }
}

fn wrong(table: &MethodTable, p: &Param, value: &Bound<'_, PyAny>) -> PyErr {
    let got = value
        .get_type()
        .name()
        .map_or_else(|_| "?".to_owned(), |n| n.to_string());
    let expected = match p.kind {
        P::Str => "str",
        P::Int => "int",
        P::Bool => "bool",
        P::ChatId => "int | str",
        P::Display => "str or a lazy text",
        P::Time => "int | float | datetime | timedelta",
        P::Obj(model) | P::List(model) | P::Union(model, _) => model.name,
        P::Generic => "a JSON-shaped value, InputFile, datetime, timedelta or to_dict() object",
    };
    PyValueError::new_err(format!(
        "{}.{}: expected {expected}, got {got}",
        table.class, p.name
    ))
}

fn is_view_of(value: &Bound<'_, PyAny>, model: &Model) -> bool {
    state(value).is_some_and(|(m, _)| std::ptr::eq(m, model))
}

/// A spike type's view, from the view itself or a wire-shaped dict (`from_dict` validates).
fn obj<'py>(
    table: &MethodTable,
    p: &Param,
    model: &'static Model,
    value: Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyAny>> {
    if is_view_of(&value, model) {
        return Ok(value);
    }
    if value.is_instance_of::<PyDict>() {
        return (model.class)(value.py()).call_method1(intern!(value.py(), "from_dict"), (value,));
    }
    Err(wrong(table, p, &value))
}

/// A value the encoder's generic writer accepts (D97), checked once at construction.
fn check_generic(value: &Bound<'_, PyAny>, depth: u32) -> bool {
    if depth > u32::from(MAX_DEPTH) {
        return false;
    }
    let py = value.py();
    if value.is_none()
        || value.is_instance_of::<PyString>()
        || value.is_instance_of::<PyInt>()
        || value.is_instance_of::<PyFloat>()
        || value.is_instance_of::<PyDateTime>()
        || value.is_instance_of::<PyDelta>()
        || value.is_instance_of::<TelegramObject>()
    {
        return true;
    }
    if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
        return value
            .try_iter()
            .is_ok_and(|items| items.flatten().all(|item| check_generic(&item, depth + 1)));
    }
    if let Ok(dict) = value.cast::<PyDict>() {
        return dict.iter().all(|(key, item)| {
            key.is_instance_of::<PyString>() && check_generic(&item, depth + 1)
        });
    }
    is_default(py, value).unwrap_or(false)
        || is_input_file(value).unwrap_or(false)
        || value.hasattr(intern!(py, "to_dict")).unwrap_or(false)
}

static INPUT_FILE: PyOnceLock<Py<PyType>> = PyOnceLock::new();

/// `isinstance(value, aiogram.types.InputFile)` (plain Python, D97).
pub(crate) fn is_input_file(value: &Bound<'_, PyAny>) -> PyResult<bool> {
    let py = value.py();
    let class = INPUT_FILE.get_or_try_init(py, || {
        py.import("aiogram.types.input_file")?
            .getattr("InputFile")?
            .cast_into::<PyType>()
            .map(Bound::unbind)
            .map_err(PyErr::from)
    })?;
    value.is_instance(class.bind(py))
}

/// The shared `Default(name)` instances (immutable), so an unset parameter costs no allocation.
static SENTINELS: PyOnceLock<Py<PyDict>> = PyOnceLock::new();

fn default_sentinel<'py>(py: Python<'py>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    let cache = SENTINELS
        .get_or_init(py, || PyDict::new(py).unbind())
        .bind(py);
    if let Some(sentinel) = cache.get_item(name)? {
        return Ok(sentinel);
    }
    let sentinel = default_class(py)?.call1((name,))?;
    // a racing thread may store its own equal instance first: either is fine
    cache.set_item(name, &sentinel)?;
    Ok(sentinel)
}

/// `(method, name)` pairs already warned about (D99), process-wide.
static WARNED: Mutex<BTreeSet<(&'static str, String)>> = Mutex::new(BTreeSet::new());
static UNKNOWN_WARNING: PyOnceLock<Py<PyType>> = PyOnceLock::new();

fn warn_unknown(py: Python<'_>, table: &MethodTable, key: &str) -> PyResult<()> {
    let pair = (table.class, key.to_owned());
    // the lock is never held while `warnings.warn` runs Python (filters, showwarning)
    let seen = |insert: bool| {
        let mut warned = WARNED.lock().unwrap_or_else(PoisonError::into_inner);
        if insert {
            warned.insert(pair.clone())
        } else {
            warned.contains(&pair)
        }
    };
    if seen(false) {
        return Ok(());
    }
    let category = UNKNOWN_WARNING.get_or_try_init(py, || {
        py.import("aiogram.warnings")?
            .getattr("AiogramUnknownParameterWarning")?
            .cast_into::<PyType>()
            .map(Bound::unbind)
            .map_err(PyErr::from)
    })?;
    let message = CString::new(format!(
        "{}: unknown parameter '{key}' is sent to Telegram as it is (D99)",
        table.class
    ))
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    // stacklevel 1: no Python frame for this constructor, so 1 is the caller's line
    PyErr::warn(py, category.bind(py), &message, 1)?;
    // recorded once shown: a warning that raised (an `error` filter) shows again next time.
    // ponytail: two threads may both warn for one new pair; a lock across `warn` would block
    seen(true);
    Ok(())
}

/// The method data of `obj`, if it is a method object.
pub(crate) fn data_of<'a>(obj: &'a Bound<'_, PyAny>) -> Option<&'a MethodData> {
    // ponytail: a cast per class; C-20's ~170 classes go through a capsule, as views do
    if let Ok(m) = obj.cast::<SendMessage>() {
        return Some(&m.get().0);
    }
    obj.cast::<ValueProbe>().ok().map(|m| &m.get().0)
}

/// Builds a method pyclass around [`MethodData`]: the keyword-only constructor (D100) with its
/// `text_signature` (`...` for a `Default(...)` default, 19 §8), `__api_method__`, GC traversal
/// and one getter per parameter (`name = index` into the table).
macro_rules! method {
    ($class:ident, $table:path, $name:literal, sig = $sig:literal, { $($getter:ident = $index:literal),* $(,)? }) => {
        #[pyo3::pyclass(frozen, module = "aiogram.methods", name = $name)]
        pub(crate) struct $class(pub(crate) $crate::methods::MethodData);

        #[pyo3::pymethods]
        impl $class {
            #[new]
            #[pyo3(signature = (**kwargs), text_signature = $sig)]
            fn __new__(
                py: pyo3::Python<'_>,
                kwargs: Option<&pyo3::Bound<'_, pyo3::types::PyDict>>,
            ) -> pyo3::PyResult<Self> {
                $crate::methods::MethodData::new(py, &$table, kwargs).map(Self)
            }

            #[classattr]
            fn __api_method__() -> &'static str {
                $table.api
            }

            fn __traverse__(&self, visit: pyo3::PyVisit<'_>) -> Result<(), pyo3::PyTraverseError> {
                self.0.traverse(&visit)
            }

            $(
                #[getter]
                fn $getter(&self, py: pyo3::Python<'_>) -> pyo3::Py<pyo3::PyAny> {
                    self.0.get(py, $index)
                }
            )*
        }
    };
}

pub(crate) use method;

/// A test-only method (plan: the DateTime rules go through the shared writer on a method the
/// spike set lacks): one DateTime and one generic parameter. Private, never sent anywhere.
static VALUE_PROBE: MethodTable = MethodTable {
    api: "valueProbe",
    class: "_ValueProbe",
    params: &[
        Param {
            name: "until_date",
            kind: P::Time,
            ..Param::OPTIONAL
        },
        Param {
            name: "value",
            ..Param::OPTIONAL
        },
    ],
};

method!(ValueProbe, VALUE_PROBE, "_ValueProbe", sig = "(*, until_date=None, value=None)", {
    until_date = 0,
    value = 1,
});

/// Fills `aiogram._core.methods`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<SendMessage>()?;
    m.add_class::<ValueProbe>()
}

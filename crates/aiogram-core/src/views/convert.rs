//! Rust value -> Python object conversions shared by every view.

use jiter::PythonParse;
use pyo3::exceptions::{PyNotImplementedError, PyValueError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyDateTime, PyString, PyTzInfo};

use crate::conv::native::iso;
use crate::decode::{INTERNED, IStr, WireEnum};

/// The interned Python strings of one wire enum (or of [`INTERNED`]), created once per process
/// (a pyclass-free global; subinterpreters are unsupported, PyO3 refuses the import).
pub(crate) type Strings = PyOnceLock<Box<[Py<PyString>]>>;

pub(crate) fn interned<'py>(
    py: Python<'py>,
    cell: &'static Strings,
    names: &'static [&'static str],
    index: usize,
) -> Bound<'py, PyString> {
    let strings = cell.get_or_init(py, || {
        names
            .iter()
            .map(|name| PyString::intern(py, name).unbind())
            .collect()
    });
    match strings.get(index) {
        Some(s) => s.bind(py).clone(),
        // `NAMES` and `KNOWN` out of step: a table bug, still a correct string
        None => PyString::new(py, names.get(index).copied().unwrap_or_default()),
    }
}

/// An enum field as `str` (`use_enum_values`): known values interned, `Unknown(value)` as is.
pub(crate) fn wire_enum<'py, E: WireEnum + PartialEq>(
    py: Python<'py>,
    cell: &'static Strings,
    value: &E,
    unknown: Option<&str>,
) -> Bound<'py, PyString> {
    if let Some(unknown) = unknown {
        return PyString::new(py, unknown);
    }
    let index = E::KNOWN
        .iter()
        .position(|known| known == value)
        .unwrap_or(usize::MAX);
    interned(py, cell, E::NAMES, index)
}

static INTERNED_STRINGS: Strings = PyOnceLock::new();

/// A small enum-like string: an [`INTERNED`] value is interned once per process.
pub(crate) fn istr<'py>(py: Python<'py>, value: &IStr) -> Bound<'py, PyString> {
    match value {
        IStr::Known(known) => match INTERNED.binary_search(known) {
            Ok(index) => interned(py, &INTERNED_STRINGS, INTERNED, index),
            Err(_) => PyString::new(py, known),
        },
        IStr::Owned(owned) => PyString::new(py, owned),
    }
}

/// A Unix time as an aware UTC `datetime`, computed here (no `fromtimestamp` call).
pub(crate) fn utc(py: Python<'_>, seconds: i64) -> PyResult<Bound<'_, PyAny>> {
    let days = seconds.div_euclid(86_400);
    let rest = seconds.rem_euclid(86_400);
    // the datetime range: years 1..=9999
    if !(-719_162..=2_932_896).contains(&days) {
        return Err(PyValueError::new_err(format!(
            "unix time {seconds} is out of the datetime range"
        )));
    }
    let date = iso::civil_from_days(days);
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)] // 0 <= rest < 86400
    let (hour, minute, second) = (
        (rest / 3600) as u8,
        (rest / 60 % 60) as u8,
        (rest % 60) as u8,
    );
    let tz = PyTzInfo::utc(py)?;
    PyDateTime::new(
        py,
        date.year,
        date.month,
        date.day,
        hour,
        minute,
        second,
        0,
        Some(&tz),
    )
    .map(Bound::into_any)
}

/// Received JSON as Python builtins (`.raw`), a fresh object on every call.
pub(crate) fn parse<'py>(py: Python<'py>, json: &[u8]) -> PyResult<Bound<'py, PyAny>> {
    PythonParse::default()
        .python_parse(py, json)
        .map_err(|e| PyValueError::new_err(e.description(json)))
}

/// A field outside the spike set (B-04): kept as raw bytes, no getter yet.
pub(crate) fn opaque(class: &str, field: &str) -> PyErr {
    PyNotImplementedError::new_err(format!("spike: {class}.{field} not in spike set"))
}

/// An `Unknown…` union member: its Python class is C-19's.
pub(crate) fn unknown_member(union: &str) -> PyErr {
    PyNotImplementedError::new_err(format!("spike: Unknown{union} is C-19"))
}

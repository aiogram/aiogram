//! `aiogram._core.decode` (stub: `aiogram/_core/decode.pyi`): the decode entry points. The Rust
//! `crate::decode` core stays pure Rust; its Python surface is here.

use std::sync::Arc;

use pyo3::exceptions::{PyException, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyTuple, PyType};

use super::convert;
use super::error::UpdateDecodeError;
use super::model::{init, instantiate};
use super::node::{Doc, Root};
use super::types::{MESSAGE_MODEL, PyUpdate, UPDATE_MODEL};
use crate::decode::{self, Decode, Options, Response};
use crate::generated::methods::SendMessage;
use crate::generated::types::{Message, Update};

/// Bodies at least this large decode detached (07 §2: Rust-only work of about 1 ms or more).
// ponytail: a size proxy for "≥ 1 ms" (about 1 GB/s); measure if a gate run says otherwise
const DETACH_BYTES: usize = 1 << 20;

/// One update body (webhook, feed). Never raises for bad input: a failure is an `Update` with
/// `decode_error` set (10 Layer 2).
#[pyfunction]
#[pyo3(signature = (raw, bot = None))]
fn decode_update<'py>(
    py: Python<'py>,
    raw: &[u8],
    bot: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let item = decode::decode_update::<Update>(Arc::from(raw), Options::default()).value;
    instantiate(py, init(PyUpdate::new(item, bot)), &UPDATE_MODEL, None)
}

/// A `getUpdates` response body: one `Update` per element, each isolated (10 Layer 2).
/// `ValueError` for an `ok: false` body or one whose envelope does not decode.
#[pyfunction]
#[pyo3(signature = (raw, bot = None))]
fn decode_updates_response<'py>(
    py: Python<'py>,
    raw: &[u8],
    bot: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyTuple>> {
    let body = if raw.len() >= DETACH_BYTES {
        py.detach(|| decode::decode_updates::<Update>(raw, Options::default()))
    } else {
        decode::decode_updates::<Update>(raw, Options::default())
    };
    let items = match body
        .map_err(|e| PyValueError::new_err(e.error.to_string()))?
        .value
    {
        Response::Ok(items) => items,
        Response::Err(error) => {
            return Err(PyValueError::new_err(format!(
                "Telegram error {}: {}",
                error
                    .error_code
                    .map_or_else(|| "?".to_owned(), |c| c.to_string()),
                error.description.as_deref().unwrap_or("")
            )));
        }
    };
    let updates = items
        .into_vec()
        .into_iter()
        .map(|item| {
            instantiate(
                py,
                init(PyUpdate::new(item, bot.clone())),
                &UPDATE_MODEL,
                None,
            )
        })
        .collect::<PyResult<Vec<_>>>()?;
    PyTuple::new(py, updates)
}

/// `{"ok": false}`: what Telegram said, for Python to map onto the 3.x exception classes (D-02).
/// `args` is `(error_code, description, parameters)`.
#[pyclass(frozen, extends = PyException, module = "aiogram._core.decode")]
pub(crate) struct ApiErrorResponse {
    #[pyo3(get)]
    error_code: Option<i64>,
    #[pyo3(get)]
    description: Option<String>,
    /// the `parameters` object as builtins
    #[pyo3(get)]
    parameters: Option<Py<PyAny>>,
}

/// A response body that does not decode (the spike error PD-29 maps to `ClientDecodeError`).
#[pyclass(frozen, extends = PyValueError, module = "aiogram._core.decode")]
pub(crate) struct ResponseDecodeError {
    /// the received body
    #[pyo3(get)]
    raw: Py<PyBytes>,
}

/// A new pyclass exception with `args` set, as an `Err`.
fn raise(error: PyResult<Bound<'_, PyAny>>, args: Bound<'_, PyTuple>) -> PyErr {
    match error.and_then(|e| e.setattr("args", args).map(|()| e)) {
        Ok(e) => PyErr::from_value(e),
        Err(e) => e,
    }
}

/// A method's response body: the result decoded as the method's return type and bound to
/// `bot` in its root view (D103). Spike: `SendMessage` → `Message` only.
#[pyfunction]
#[pyo3(signature = (method, raw, bot = None))]
fn decode_response<'py>(
    py: Python<'py>,
    method: &Bound<'py, PyType>,
    raw: &[u8],
    bot: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    if !method.is(py.get_type::<SendMessage>()) {
        return Err(PyTypeError::new_err(format!(
            "decode_response: no return type for {} (spike: SendMessage only)",
            method.qualname()?
        )));
    }
    let read = <Message as Decode>::decode;
    let body = if raw.len() >= DETACH_BYTES {
        py.detach(|| decode::decode_response(raw, read, Options::default()))
    } else {
        decode::decode_response(raw, read, Options::default())
    };
    match body {
        Ok(decoded) => match decoded.value {
            Response::Ok(message) => {
                let doc = Arc::new(Doc {
                    raw: Arc::from(raw),
                    root: Root::Value(Box::new(message)),
                    canonical: false,
                });
                (MESSAGE_MODEL.wrap)(py, doc, bot, None)
            }
            Response::Err(error) => {
                let parameters = match error.parameters.and_then(|r| r.slice(raw)) {
                    Some(json) => Some(convert::parse(py, json)?.unbind()),
                    None => None,
                };
                let description = error.description.map(String::from);
                let args = (error.error_code, description.clone(), parameters.as_ref())
                    .into_pyobject(py)?;
                let error = ApiErrorResponse {
                    error_code: error.error_code,
                    description,
                    parameters,
                };
                Err(raise(Bound::new(py, error).map(Bound::into_any), args))
            }
        },
        Err(error) => {
            let args = PyTuple::new(py, [error.error.to_string()])?;
            let error = ResponseDecodeError {
                raw: PyBytes::new(py, raw).unbind(),
            };
            Err(raise(Bound::new(py, error).map(Bound::into_any), args))
        }
    }
}

/// Fills `aiogram._core.decode`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<UpdateDecodeError>()?;
    m.add_class::<ApiErrorResponse>()?;
    m.add_class::<ResponseDecodeError>()?;
    m.add_function(wrap_pyfunction!(decode_response, m)?)?;
    m.add_function(wrap_pyfunction!(decode_update, m)?)?;
    m.add_function(wrap_pyfunction!(decode_updates_response, m)?)
}

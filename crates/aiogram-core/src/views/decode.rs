//! `aiogram._core.decode` (stub: `aiogram/_core/decode.pyi`): the decode entry points. The Rust
//! `crate::decode` core stays pure Rust; its Python surface is here.

use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyTuple;

use super::error::UpdateDecodeError;
use super::model::{init, instantiate};
use super::types::{PyUpdate, UPDATE_MODEL};
use crate::decode::{self, Options, Response};
use crate::generated::types::Update;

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

/// Fills `aiogram._core.decode`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<UpdateDecodeError>()?;
    m.add_function(wrap_pyfunction!(decode_update, m)?)?;
    m.add_function(wrap_pyfunction!(decode_updates_response, m)?)
}

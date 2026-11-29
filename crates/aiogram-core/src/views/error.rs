//! The Python class of a per-update decode failure (10 Layer 2).

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyString};

use crate::decode::UpdateError;

/// An update that did not decode: `Update.decode_error`. A `ValueError`, as `from_json` raises.
#[pyclass(frozen, extends = PyValueError, module = "aiogram.exceptions", name = "UpdateDecodeError")]
pub(crate) struct UpdateDecodeError {
    /// the JSON path of the failure, `message.entities[2].type`; empty for the root
    #[pyo3(get)]
    path: String,
    /// what failed, without the path
    #[pyo3(get)]
    message: String,
    /// the update's received bytes
    #[pyo3(get)]
    raw: Py<PyBytes>,
    #[pyo3(get)]
    update_id: Option<i64>,
    text: String,
}

impl UpdateDecodeError {
    pub(crate) fn build<'py>(
        py: Python<'py>,
        failure: &UpdateError,
        raw: &[u8],
    ) -> PyResult<Bound<'py, PyAny>> {
        let path = failure.error.path();
        let text = failure.error.to_string();
        let message = text
            .strip_prefix(&format!("{path}: "))
            .unwrap_or(&text)
            .to_owned();
        let error = Self {
            path,
            message,
            raw: PyBytes::new(py, raw).unbind(),
            update_id: failure.update_id,
            text,
        };
        Ok(Bound::new(py, PyClassInitializer::from(error))?.into_any())
    }
}

#[pymethods]
impl UpdateDecodeError {
    fn __str__(&self) -> &str {
        &self.text
    }

    fn __repr__(&self, py: Python<'_>) -> PyResult<String> {
        Ok(format!(
            "UpdateDecodeError({})",
            PyString::new(py, &self.text).repr()?
        ))
    }
}

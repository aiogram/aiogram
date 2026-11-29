//! `User` helpers (D11), ported from 3.x `aiogram/types/user.py`. Stub: `user_ext.pyi`.
//!
//! A Rust name here is the Python name (no `name =` / `getter(x)`): a member named like a
//! generated one then fails compilation (E0592, `tests/ext_collision.rs`).

use pyo3::prelude::*;
use pyo3::types::PyString;

use super::PyUser;
use crate::views::html::escape;

#[pymethods]
impl PyUser {
    /// `first_name`, then `last_name` when it is not empty.
    #[getter]
    fn full_name(&self) -> String {
        let user = self.0.data();
        match user.last_name.as_deref() {
            Some(last) if !last.is_empty() => format!("{} {last}", user.first_name),
            _ => user.first_name.to_string(),
        }
    }

    /// An HTML link to the user (`tg://user?id=…`); `name` (default `full_name`) is escaped.
    #[pyo3(signature = (name = None))]
    fn mention_html<'py>(
        &self,
        py: Python<'py>,
        name: Option<Bound<'py, PyString>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let open = format!("<a href=\"tg://user?id={}\">", self.0.data().id);
        let name = match &name {
            None => self.full_name(),
            Some(name) => match name.to_str() {
                Ok(name) => name.to_owned(),
                // a lone surrogate has no UTF-8 form: escape with str methods, as `html.escape`
                Err(_) => {
                    let mut escaped = name.clone().into_any();
                    for (from, to) in [("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")] {
                        escaped = escaped.call_method1("replace", (from, to))?;
                    }
                    return PyString::new(py, &open).add(escaped)?.add("</a>");
                }
            },
        };
        let mut out = open;
        escape(&mut out, &name, false);
        out.push_str("</a>");
        Ok(PyString::new(py, &out).into_any())
    }
}

/// Compiled only by `tests/ext_collision.rs`: an ext getter named like the generated one.
#[cfg(aiogram_ext_collision)]
#[pymethods]
impl PyUser {
    #[getter]
    fn first_name(&self) -> String {
        String::new()
    }
}

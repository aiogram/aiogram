//! `User` helpers (D11), ported from 3.x `aiogram/types/user.py`. Stub: `user_ext.pyi`.
//!
//! A Rust name here is the Python name (no `name =` / `getter(x)`): a member named like a
//! generated one then fails compilation (E0592, `tests/ext_collision.rs`).

use pyo3::prelude::*;

use super::PyUser;
use super::message_ext::escape;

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
    fn mention_html(&self, name: Option<&str>) -> String {
        let full;
        let name = match name {
            Some(name) => name,
            None => {
                full = self.full_name();
                &full
            }
        };
        let mut out = format!("<a href=\"tg://user?id={}\">", self.0.data().id);
        escape(&mut out, name, false);
        out.push_str("</a>");
        out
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

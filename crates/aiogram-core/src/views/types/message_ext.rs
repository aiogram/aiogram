//! `Message` helpers (D11), ported from 3.x `aiogram/types/message.py`. Stub: `message_ext.pyi`.
//!
//! `html_text` runs the minimal HTML unparse of [`crate::views::html`].

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use super::PyMessage;
use crate::views::html::unparse_html;

#[pymethods]
impl PyMessage {
    /// The text (else the caption) with its entities as Telegram HTML, as 3.x `html_decoration`
    /// renders it.
    #[getter]
    fn html_text(&self) -> PyResult<String> {
        let m = self.0.data();
        // 3.x: `text or caption or ""` and `entities or caption_entities or []`, chosen apart
        let text = match m.text.as_deref() {
            Some(text) if !text.is_empty() => text,
            _ => m.caption.as_deref().unwrap_or(""),
        };
        let entities = match m.entities.as_deref() {
            Some(entities) if !entities.is_empty() => entities,
            _ => m.caption_entities.as_deref().unwrap_or(&[]),
        };
        unparse_html(text, entities).map_err(PyValueError::new_err)
    }
}

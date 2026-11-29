//! One view class per spike type (B-04 `generated::types`), `module = "aiogram.types"`.
//!
//! Getters use Python names (`from_user`). Opaque fields (outside the spike set) and `Unknown…`
//! union members raise `NotImplementedError` (B-04 Q1, C-19 owns the `Unknown…` classes).
//!
//! Hand-written helpers (D11) are `<type>_ext.rs` files: a separate `#[pymethods]` block each
//! (`multiple-pymethods`) with a sibling `<type>_ext.pyi` stub fragment.

mod callback_query;
mod chat;
mod inaccessible_message;
mod inline_keyboard;
mod link_preview_options;
mod message;
mod message_entity;
mod message_ext;
mod message_origin;
mod photo_size;
mod text_quote;
mod update;
mod user;
mod user_ext;

pub(crate) use callback_query::PyCallbackQuery;
pub(crate) use chat::{PyChat, chat_type};
pub(crate) use inaccessible_message::PyInaccessibleMessage;
pub(crate) use inline_keyboard::{PyInlineKeyboardButton, PyInlineKeyboardMarkup};
pub(crate) use link_preview_options::PyLinkPreviewOptions;
pub(crate) use message::PyMessage;
pub(crate) use message_entity::PyMessageEntity;
pub(crate) use message_origin::{
    PyMessageOriginChannel, PyMessageOriginChat, PyMessageOriginHiddenUser, PyMessageOriginUser,
};
pub(crate) use photo_size::PyPhotoSize;
pub(crate) use text_quote::PyTextQuote;
pub(crate) use update::PyUpdate;
pub(crate) use user::PyUser;

/// No `freelist` (08 §7 item 6): pyo3 0.30 reuses a freed object without `PyObject_GC_Track`,
/// so a reused view is invisible to the GC and a cycle through it leaks.
///
/// The view class of a decoded type: the shared members (GC, `.raw`, `.raw_json`) plus the
/// getters in `{ ... }`.
macro_rules! view {
    ($class:ident($data:ty, $table:path, $words:literal), $name:literal, { $($getters:tt)* }) => {
        impl $crate::views::cache::Viewed for $data {
            const CACHED: &'static [u64] = &$crate::views::cache::cached_mask::<$words>(&$table);
            fn span(&self) -> $crate::decode::Raw {
                self.meta.span
            }
            fn present(&self) -> &[u64] {
                &self.meta.present
            }
        }

        #[pyo3::pyclass(frozen, module = "aiogram.types", name = $name)]
        pub(crate) struct $class(pub(crate) $crate::views::cache::View<$data>);

        #[pyo3::pymethods]
        // getters carry the Python names (`from_user`)
        #[allow(clippy::wrong_self_convention)]
        impl $class {
            fn __traverse__(&self, visit: pyo3::PyVisit<'_>) -> Result<(), pyo3::PyTraverseError> {
                self.0.traverse(&visit)
            }

            fn __clear__(&self) {
                self.0.clear()
            }

            /// The received object as a fresh `dict` (D108).
            #[getter]
            fn raw<'py>(&self, py: pyo3::Python<'py>) -> pyo3::PyResult<pyo3::Bound<'py, pyo3::PyAny>> {
                self.0.raw(py)
            }

            /// The received bytes of this object (D108).
            #[getter]
            fn raw_json<'py>(&self, py: pyo3::Python<'py>) -> pyo3::Bound<'py, pyo3::types::PyBytes> {
                self.0.raw_json(py)
            }

            $($getters)*
        }
    };
}

pub(crate) use view;

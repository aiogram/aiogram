//! Python views over the decoded spike tree (B-05, 01 §3.1): `aiogram._core.views` (stub:
//! `aiogram/_core/views.pyi`) and `aiogram._core.decode` ([`decode`]).
//!
//! - [`node`]: a view's data, `Arc<Doc>` + a pointer into the immutable tree;
//! - [`cache`]: the per-view sparse cache (R03, R04) and the shared getter helpers;
//! - [`convert`]: interned enum strings, UTC datetimes, `.raw`;
//! - [`types`]: one view class per spike type;
//! - [`model`]: the per-type vtable and the `TelegramObject` base (B-06): constructors,
//!   `to_json` / `to_dict` / `from_*` / `replace`, `==` / `hash` / `repr` / pickle;
//! - [`canon`], [`encode`]: canonical bytes, and Python values → JSON;
//! - [`routing`]: `Update.routing_keys()` (13 B14);
//! - [`error`]: `UpdateDecodeError` (10 Layer 2);
//! - [`html`]: `html.escape` and the minimal HTML unparse of the `*_ext.rs` helpers (B-10);
//! - [`registry`]: `aiogram._core.registry`, the registered subclasses (B-08).
//!
//! Not wired into `aiogram.types` (PD-03): the classes only claim that module.

mod cache;
pub(crate) mod canon;
mod convert;
pub(crate) mod decode;
pub(crate) mod encode;
mod error;
mod html;
pub(crate) mod model;
mod node;
pub(crate) mod registry;
mod routing;
#[cfg(test)]
mod tests;
pub(crate) mod types;

use pyo3::prelude::*;

use types::*;

/// Fills `aiogram._core.views`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<model::TelegramObject>()?;
    m.add_function(wrap_pyfunction!(model::_load, m)?)?;
    m.add_class::<PyUpdate>()?;
    m.add_class::<PyMaybeInaccessibleMessage>()?;
    m.add_class::<PyMessageOrigin>()?;
    m.add_class::<PyMessage>()?;
    m.add_class::<PyUser>()?;
    m.add_class::<PyChat>()?;
    m.add_class::<PyMessageEntity>()?;
    m.add_class::<PyPhotoSize>()?;
    m.add_class::<PyTextQuote>()?;
    m.add_class::<PyInlineKeyboardMarkup>()?;
    m.add_class::<PyInlineKeyboardButton>()?;
    m.add_class::<PyCallbackQuery>()?;
    m.add_class::<PyInaccessibleMessage>()?;
    m.add_class::<PyMessageOriginUser>()?;
    m.add_class::<PyMessageOriginHiddenUser>()?;
    m.add_class::<PyMessageOriginChat>()?;
    m.add_class::<PyMessageOriginChannel>()?;
    m.add_class::<PyLinkPreviewOptions>()?;
    m.add_class::<PyReplyParameters>()?;
    m.add_class::<routing::RoutingKeys>()
}

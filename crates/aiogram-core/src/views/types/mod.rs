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
mod reply_parameters;
mod text_quote;
mod update;
mod user;
mod user_ext;

pub(crate) use callback_query::PyCallbackQuery;
pub(crate) use chat::{PyChat, chat_type};
pub(crate) use inaccessible_message::{PyInaccessibleMessage, PyMaybeInaccessibleMessage};
pub(crate) use inline_keyboard::{
    INLINE_KEYBOARD_MARKUP_MODEL, PyInlineKeyboardButton, PyInlineKeyboardMarkup,
};
pub(crate) use link_preview_options::{LINK_PREVIEW_OPTIONS_MODEL, PyLinkPreviewOptions};
pub(crate) use message::{MESSAGE_MODEL, PyMessage};
pub(crate) use message_entity::{MESSAGE_ENTITY_MODEL, PyMessageEntity};
pub(crate) use message_origin::{
    PyMessageOrigin, PyMessageOriginChannel, PyMessageOriginChat, PyMessageOriginHiddenUser,
    PyMessageOriginUser,
};
pub(crate) use photo_size::PyPhotoSize;
pub(crate) use reply_parameters::{PyReplyParameters, REPLY_PARAMETERS_MODEL};
pub(crate) use text_quote::PyTextQuote;
pub(crate) use update::{PyUpdate, UPDATE_MODEL};
pub(crate) use user::PyUser;

/// Every view class's model, for the pickle loader (`_load`).
pub(crate) static MODELS: &[&crate::views::model::Model] = &[
    &update::UPDATE_MODEL,
    &message::MESSAGE_MODEL,
    &user::USER_MODEL,
    &chat::CHAT_MODEL,
    &message_entity::MESSAGE_ENTITY_MODEL,
    &photo_size::PHOTO_SIZE_MODEL,
    &text_quote::TEXT_QUOTE_MODEL,
    &inline_keyboard::INLINE_KEYBOARD_MARKUP_MODEL,
    &inline_keyboard::INLINE_KEYBOARD_BUTTON_MODEL,
    &callback_query::CALLBACK_QUERY_MODEL,
    &inaccessible_message::INACCESSIBLE_MESSAGE_MODEL,
    &message_origin::MESSAGE_ORIGIN_USER_MODEL,
    &message_origin::MESSAGE_ORIGIN_HIDDEN_USER_MODEL,
    &message_origin::MESSAGE_ORIGIN_CHAT_MODEL,
    &message_origin::MESSAGE_ORIGIN_CHANNEL_MODEL,
    &link_preview_options::LINK_PREVIEW_OPTIONS_MODEL,
    &reply_parameters::REPLY_PARAMETERS_MODEL,
];

/// No `freelist` (08 §7 item 6): pyo3 0.30 reuses a freed object without `PyObject_GC_Track`,
/// so a reused view is invisible to the GC and a cycle through it leaks.
///
/// The view class of a decoded type: its `Model` (B-06 vtable: `kids` are the child types of
/// its `Object` / `Array` fields, `consts` its fixed values, `bot_defaults` its fields with a
/// bot default, optional), the keyword-only constructor with
/// its `text_signature` (`...` for a `Default(...)` default, 19 §8), the shared members (GC,
/// `.raw`, `.raw_json`) plus the getters in `{ ... }`. The shared surface is on the base,
/// `TelegramObject`; `extends = <base>` puts a Bot API base (`MessageOrigin`, ...) between them.
/// Every class is `subclass` (B-08: user subclasses, `_core.registry`).
macro_rules! view {
    (
        $class:ident($data:ty, $table:path, $words:literal), $name:literal,
        model = $model:ident, kids = [$($kids:tt)*], consts = [$($consts:tt)*],
        $(bot_defaults = [$($bot_defaults:tt)*],)? sig = $sig:literal,
        { $($getters:tt)* }
    ) => {
        $crate::views::types::view!(
            $class($data, $table, $words), $name, extends = $crate::views::model::TelegramObject,
            model = $model, kids = [$($kids)*], consts = [$($consts)*],
            $(bot_defaults = [$($bot_defaults)*],)? sig = $sig,
            { $($getters)* }
        );
    };
    (
        $class:ident($data:ty, $table:path, $words:literal), $name:literal, extends = $base:path,
        model = $model:ident, kids = [$($kids:tt)*], consts = [$($consts:tt)*],
        $(bot_defaults = [$($bot_defaults:tt)*],)? sig = $sig:literal,
        { $($getters:tt)* }
    ) => {
        impl $crate::views::cache::Viewed for $data {
            const CACHED: &'static [u64] = &$crate::views::cache::cached_mask::<$words>(&$table);
            fn span(&self) -> $crate::decode::Raw {
                self.meta.span
            }
            fn present(&self) -> &[u64] {
                &self.meta.present
            }
        }

        pub(crate) static $model: $crate::views::model::Model = $crate::views::model::Model {
            name: $name,
            table: &$table,
            kids: &[$($kids)*],
            consts: &[$($consts)*],
            bot_defaults: &[$($($bot_defaults)*)?],
            decode: <$class as $crate::views::model::ViewClass>::decode_root,
            wrap: <$class as $crate::views::model::ViewClass>::wrap_root,
            rebind: <$class as $crate::views::model::ViewClass>::rebind,
            view: <$class as $crate::views::model::ViewClass>::erased,
            class: <$class as pyo3::PyTypeInfo>::type_object,
            sub: $crate::views::model::Model::unregistered(),
        };

        #[pyo3::pyclass(
            subclass,
            frozen,
            extends = $base,
            module = "aiogram.types",
            name = $name
        )]
        pub(crate) struct $class(pub(crate) $crate::views::cache::View<$data>);

        impl $crate::views::model::ViewClass for $class {
            type Data = $data;
            fn make(view: $crate::views::cache::View<$data>) -> Self {
                Self(view)
            }
            fn view(&self) -> &$crate::views::cache::View<$data> {
                &self.0
            }
            fn model() -> &'static $crate::views::model::Model {
                &$model
            }
        }

        #[pyo3::pymethods]
        // getters carry the Python names (`from_user`)
        #[allow(clippy::wrong_self_convention)]
        impl $class {
            #[new]
            #[pyo3(signature = (**kwargs), text_signature = $sig)]
            fn __new__(
                py: pyo3::Python<'_>,
                kwargs: Option<&pyo3::Bound<'_, pyo3::types::PyDict>>,
            ) -> pyo3::PyResult<pyo3::PyClassInitializer<Self>> {
                <Self as $crate::views::model::ViewClass>::construct(py, &$model, kwargs)
            }

            /// The class's B-06 vtable (a capsule).
            #[classattr]
            fn _aiogram_model(
                py: pyo3::Python<'_>,
            ) -> pyo3::PyResult<pyo3::Bound<'_, pyo3::types::PyCapsule>> {
                $crate::views::model::capsule(py, &$model)
            }

            fn __traverse__(&self, visit: pyo3::PyVisit<'_>) -> Result<(), pyo3::PyTraverseError> {
                self.0.traverse(&visit)
            }

            fn __clear__(&self) {
                self.0.clear()
            }

            /// The object as a fresh `dict` of its bytes (D108).
            #[getter]
            fn raw<'py>(&self, py: pyo3::Python<'py>) -> pyo3::PyResult<pyo3::Bound<'py, pyo3::PyAny>> {
                self.0.raw(py)
            }

            /// The object's bytes: as received, or canonical `to_json()` bytes for a
            /// constructed or replaced object (D108).
            #[getter]
            fn raw_json<'py>(&self, py: pyo3::Python<'py>) -> pyo3::Bound<'py, pyo3::types::PyBytes> {
                self.0.raw_json(py)
            }

            $($getters)*
        }
    };
}

pub(crate) use view;

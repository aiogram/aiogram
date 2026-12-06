//! `Update` view: the root of a decoded document, or a per-update decode failure (10 Layer 2).

use std::sync::Arc;

use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyCapsule, PyDict, PyType};
use pyo3::{PyTraverseError, PyVisit};

use super::callback_query::CALLBACK_QUERY_MODEL;
use super::message::MESSAGE_MODEL;
use super::{PyCallbackQuery, PyMessage};
use crate::decode::{Decode, DecodeResult, Item, Raw, UpdateError, cold_get};
use crate::generated::types::{UPDATE, Update, UpdateCold as C, update_field as F};
use crate::views::cache::{PySlot, View, Viewed, cached_mask};
use crate::views::convert;
use crate::views::encode::{self, Built};
use crate::views::error::UpdateDecodeError;
use crate::views::model::{
    self, AnyView, Kid, Model, TelegramObject, ViewClass, init, instantiate,
};
use crate::views::node::{Doc, Node, Root};
use crate::views::routing;

impl Viewed for Update {
    const CACHED: &'static [u64] = &cached_mask::<1>(&UPDATE);
    fn span(&self) -> Raw {
        self.meta.span
    }
    fn present(&self) -> &[u64] {
        &self.meta.present
    }
}

enum Inner {
    Decoded(View<Update>),
    /// the document's root is `Root::Failed`
    Failed {
        doc: Arc<Doc>,
        bot: PySlot,
    },
}

impl Inner {
    fn error(doc: &Doc) -> Option<&UpdateError> {
        match &doc.root {
            Root::Failed(error) => Some(error),
            Root::Update(_) | Root::Value(_) => None,
        }
    }
}

/// The `Update` vtable (B-06), written by hand: `PyUpdate` is no `view!` class (it can hold a
/// failed update).
pub(crate) static UPDATE_MODEL: Model = Model {
    name: "Update",
    table: &UPDATE,
    kids: &[
        (F::MESSAGE, Kid::Obj(&MESSAGE_MODEL)),
        (F::EDITED_MESSAGE, Kid::Obj(&MESSAGE_MODEL)),
        (F::CHANNEL_POST, Kid::Obj(&MESSAGE_MODEL)),
        (F::CALLBACK_QUERY, Kid::Obj(&CALLBACK_QUERY_MODEL)),
    ],
    consts: &[],
    bot_defaults: &[],
    decode: decode_root,
    wrap: wrap_root,
    rebind,
    view: erased,
    class: <PyUpdate as pyo3::PyTypeInfo>::type_object,
    sub: Model::unregistered(),
};

fn decode_root(data: &[u8]) -> DecodeResult<Root> {
    Update::from_slice(data, 0).map(Root::Update)
}

fn wrap_root<'py>(
    py: Python<'py>,
    doc: Arc<Doc>,
    bot: Option<Bound<'py, PyAny>>,
    ty: Option<&Bound<'py, PyType>>,
) -> PyResult<Bound<'py, PyAny>> {
    instantiate(py, init(PyUpdate::from_doc(doc, bot)), &UPDATE_MODEL, ty)
}

/// A new view of the same document (a failed update stays failed) with `bot`.
fn rebind<'py>(
    obj: &Bound<'py, PyAny>,
    bot: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let doc = Arc::clone(obj.cast::<PyUpdate>()?.get().doc());
    wrap_root(obj.py(), doc, bot, Some(&obj.get_type()))
}

fn erased<'a>(obj: &'a Bound<'_, PyAny>) -> Option<&'a dyn AnyView> {
    let update = obj.cast::<PyUpdate>().ok()?;
    Some(update.get() as &dyn AnyView)
}

impl AnyView for PyUpdate {
    fn doc(&self) -> &Arc<Doc> {
        match &self.inner {
            Inner::Decoded(view) => view.node.doc(),
            Inner::Failed { doc, .. } => doc,
        }
    }
    fn bytes(&self) -> &[u8] {
        match &self.inner {
            Inner::Decoded(view) => view.raw_bytes(),
            Inner::Failed { doc, .. } => &doc.raw,
        }
    }
    fn bot<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyAny>> {
        match &self.inner {
            Inner::Decoded(view) => view.bot(py),
            Inner::Failed { bot, .. } => bot.get(py),
        }
    }
    fn slot(&self, id: u16) -> Option<&PySlot> {
        match &self.inner {
            Inner::Decoded(view) => view.slot(id),
            Inner::Failed { .. } => None,
        }
    }
    fn failed(&self) -> bool {
        matches!(self.inner, Inner::Failed { .. })
    }
}

#[pyclass(subclass, frozen, extends = TelegramObject, module = "aiogram.types", name = "Update")]
pub(crate) struct PyUpdate {
    inner: Inner,
    /// `routing_keys()`, built on the first call
    keys: PySlot,
    /// `decode_error`, built on the first read
    error: PySlot,
}

impl PyUpdate {
    /// The view of one decoded update (or of its failure) with bot `bot`.
    pub(crate) fn new(item: Item<Update>, bot: Option<Bound<'_, PyAny>>) -> Self {
        let Item { raw, data } = item;
        let root = match data {
            Ok(update) => Root::Update(update),
            Err(error) => Root::Failed(error),
        };
        let doc = Arc::new(Doc {
            raw,
            root,
            canonical: false,
        });
        Self::from_doc(doc, bot)
    }

    /// The view of a document whose root is an update (or its failure).
    pub(crate) fn from_doc(doc: Arc<Doc>, bot: Option<Bound<'_, PyAny>>) -> Self {
        let inner = match Node::root(Arc::clone(&doc), Root::get::<Update>) {
            Some(node) => Inner::Decoded(View::new(node, bot)),
            None => Inner::Failed {
                doc,
                bot: PySlot::new(bot),
            },
        };
        Self {
            inner,
            keys: PySlot::new(None),
            error: PySlot::new(None),
        }
    }

    fn event<'py, U: Viewed, K: ViewClass<Data = U>>(
        &self,
        py: Python<'py>,
        id: u16,
        f: impl for<'a> FnOnce(&'a Update) -> Option<&'a U>,
        make: fn(View<U>) -> K,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        match &self.inner {
            Inner::Decoded(view) => view.obj(py, id, f, make),
            Inner::Failed { .. } => Ok(None),
        }
    }
}

#[pymethods]
impl PyUpdate {
    #[new]
    #[pyo3(signature = (**kwargs), text_signature = "(*, update_id, message=None, edited_message=None, channel_post=None, edited_channel_post=None, business_connection=None, business_message=None, edited_business_message=None, deleted_business_messages=None, guest_message=None, message_reaction=None, message_reaction_count=None, inline_query=None, chosen_inline_result=None, callback_query=None, shipping_query=None, pre_checkout_query=None, purchased_paid_media=None, poll=None, poll_answer=None, my_chat_member=None, chat_member=None, chat_join_request=None, chat_boost=None, removed_chat_boost=None, managed_bot=None, subscription=None, stopped_message_generation=None, widget_query=None, shared_widget_query=None, **extras)")]
    fn __new__(
        py: Python<'_>,
        kwargs: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<PyClassInitializer<Self>> {
        let Built { doc, seeds } = encode::build(py, &UPDATE_MODEL, None, kwargs, true)?;
        let update = Self::from_doc(Arc::clone(&doc), None);
        model::seed(py, &UPDATE_MODEL, &update, &doc, None, seeds)?;
        Ok(init(update))
    }

    /// The class's B-06 vtable (a capsule).
    #[classattr]
    fn _aiogram_model(py: Python<'_>) -> PyResult<Bound<'_, PyCapsule>> {
        model::capsule(py, &UPDATE_MODEL)
    }

    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        match &self.inner {
            Inner::Decoded(view) => view.traverse(&visit)?,
            Inner::Failed { bot, .. } => bot.traverse(&visit)?,
        }
        self.keys.traverse(&visit)?;
        self.error.traverse(&visit)
    }

    fn __clear__(&self) {
        match &self.inner {
            Inner::Decoded(view) => view.clear(),
            Inner::Failed { bot, .. } => bot.clear(),
        }
        self.keys.clear();
        self.error.clear();
    }

    /// The received update as a fresh `dict` (D108); `ValueError` when it is not valid JSON.
    #[getter]
    fn raw<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        match &self.inner {
            Inner::Decoded(view) => view.raw(py),
            Inner::Failed { doc, .. } => convert::parse(py, &doc.raw),
        }
    }

    /// The bytes of this update: as received, or canonical `to_json()` bytes for a constructed
    /// or replaced one (D108).
    #[getter]
    fn raw_json<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        match &self.inner {
            Inner::Decoded(view) => view.raw_json(py),
            Inner::Failed { doc, .. } => PyBytes::new(py, &doc.raw),
        }
    }

    /// `None` for a failed update whose id the scanner could not read.
    #[getter]
    fn update_id(&self) -> Option<i64> {
        match &self.inner {
            Inner::Decoded(view) => Some(view.data().update_id),
            Inner::Failed { doc, .. } => Inner::error(doc).and_then(|e| e.update_id),
        }
    }

    /// Why this update did not decode (`UpdateDecodeError`), else `None` (10 Layer 2).
    #[getter]
    fn decode_error<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        let Inner::Failed { doc, .. } = &self.inner else {
            return Ok(None);
        };
        let Some(failure) = Inner::error(doc) else {
            return Ok(None);
        };
        if let Some(hit) = self.error.get(py) {
            return Ok(Some(hit));
        }
        let error = UpdateDecodeError::build(py, failure, &doc.raw)?;
        Ok(Some(self.error.publish(error)))
    }

    /// The routing keys of this update, built once per view (13 B14).
    fn routing_keys<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        if let Some(hit) = self.keys.get(py) {
            return Ok(hit);
        }
        let update = match &self.inner {
            Inner::Decoded(view) => Some((view.data(), &*view.node.doc().raw)),
            Inner::Failed { .. } => None,
        };
        let keys = Bound::new(py, routing::keys(py, update)?)?.into_any();
        Ok(self.keys.publish(keys))
    }

    #[getter]
    fn message<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.event(
            py,
            F::MESSAGE,
            |u| match cold_get(&u.cold, F::MESSAGE) {
                Some(C::Message(v)) => Some(&**v),
                _ => None,
            },
            PyMessage,
        )
    }

    #[getter]
    fn edited_message<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.event(
            py,
            F::EDITED_MESSAGE,
            |u| match cold_get(&u.cold, F::EDITED_MESSAGE) {
                Some(C::EditedMessage(v)) => Some(&**v),
                _ => None,
            },
            PyMessage,
        )
    }

    #[getter]
    fn channel_post<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.event(
            py,
            F::CHANNEL_POST,
            |u| match cold_get(&u.cold, F::CHANNEL_POST) {
                Some(C::ChannelPost(v)) => Some(&**v),
                _ => None,
            },
            PyMessage,
        )
    }

    #[getter]
    fn callback_query<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.event(
            py,
            F::CALLBACK_QUERY,
            |u| match cold_get(&u.cold, F::CALLBACK_QUERY) {
                Some(C::CallbackQuery(v)) => Some(&**v),
                _ => None,
            },
            PyCallbackQuery,
        )
    }

    #[getter]
    fn edited_channel_post(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "edited_channel_post"))
    }

    #[getter]
    fn business_connection(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "business_connection"))
    }

    #[getter]
    fn business_message(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "business_message"))
    }

    #[getter]
    fn edited_business_message(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "edited_business_message"))
    }

    #[getter]
    fn deleted_business_messages(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "deleted_business_messages"))
    }

    #[getter]
    fn guest_message(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "guest_message"))
    }

    #[getter]
    fn message_reaction(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "message_reaction"))
    }

    #[getter]
    fn message_reaction_count(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "message_reaction_count"))
    }

    #[getter]
    fn inline_query(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "inline_query"))
    }

    #[getter]
    fn chosen_inline_result(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "chosen_inline_result"))
    }

    #[getter]
    fn shipping_query(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "shipping_query"))
    }

    #[getter]
    fn pre_checkout_query(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "pre_checkout_query"))
    }

    #[getter]
    fn purchased_paid_media(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "purchased_paid_media"))
    }

    #[getter]
    fn poll(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "poll"))
    }

    #[getter]
    fn poll_answer(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "poll_answer"))
    }

    #[getter]
    fn my_chat_member(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "my_chat_member"))
    }

    #[getter]
    fn chat_member(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "chat_member"))
    }

    #[getter]
    fn chat_join_request(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "chat_join_request"))
    }

    #[getter]
    fn chat_boost(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "chat_boost"))
    }

    #[getter]
    fn removed_chat_boost(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "removed_chat_boost"))
    }

    #[getter]
    fn managed_bot(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "managed_bot"))
    }

    #[getter]
    fn subscription(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "subscription"))
    }

    #[getter]
    fn stopped_message_generation(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "stopped_message_generation"))
    }

    #[getter]
    fn widget_query(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "widget_query"))
    }

    #[getter]
    fn shared_widget_query(&self) -> PyResult<()> {
        Err(convert::opaque("Update", "shared_widget_query"))
    }
}

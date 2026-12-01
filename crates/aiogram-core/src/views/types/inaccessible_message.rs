//! `InaccessibleMessage` view, and the `MaybeInaccessibleMessage` union's dispatch.

use super::chat::CHAT_MODEL;
use super::message::MESSAGE_MODEL;
use crate::views::model::{Kid, Parent, TelegramObject, UnionModel};
use pyo3::prelude::*;

use super::{PyChat, PyMessage, view};
use crate::generated::types::{INACCESSIBLE_MESSAGE, InaccessibleMessage};
use crate::generated::unions::MaybeInaccessibleMessage;
use crate::views::cache::{View, Viewed};
use crate::views::convert;
use crate::views::node::Node;

/// `MaybeInaccessibleMessage` as data (B-06): `date == 0` selects `InaccessibleMessage`, any
/// other value (or none) `Message`, as the decoder does.
pub(crate) static MAYBE_INACCESSIBLE_MESSAGE: UnionModel = UnionModel {
    name: "MaybeInaccessibleMessage",
    key: "date",
    arms: &[(b"0", &INACCESSIBLE_MESSAGE_MODEL)],
    other: Some(&MESSAGE_MODEL),
};

/// The `MaybeInaccessibleMessage` base (D83: the primary Bot API base is the real pyclass parent). Abstract: no
/// constructor and no model, so `from_json` / `register` on it raise `TypeError`.
#[pyclass(subclass, frozen, extends = TelegramObject, module = "aiogram.types", name = "MaybeInaccessibleMessage")]
pub(crate) struct PyMaybeInaccessibleMessage;

impl Parent for PyMaybeInaccessibleMessage {
    fn initializer() -> PyClassInitializer<Self> {
        TelegramObject::initializer().add_subclass(Self)
    }
}

/// The view of a `MaybeInaccessibleMessage` member, from a parent view `parent`.
pub(crate) fn maybe_inaccessible<'py, T: Viewed>(
    py: Python<'py>,
    parent: &View<T>,
    node: Node<MaybeInaccessibleMessage>,
) -> PyResult<Bound<'py, PyAny>> {
    use MaybeInaccessibleMessage as M;
    if let Some(message) = node.child(|u| match u {
        M::Message(m) => Some(&**m),
        _ => None,
    }) {
        return parent.wrap(py, message, PyMessage);
    }
    if let Some(message) = node.child(|u| match u {
        M::Inaccessible(m) => Some(m),
        _ => None,
    }) {
        return parent.wrap(py, message, PyInaccessibleMessage);
    }
    Err(convert::unknown_member("MaybeInaccessibleMessage"))
}

view!(
    PyInaccessibleMessage(InaccessibleMessage, INACCESSIBLE_MESSAGE, 1),
    "InaccessibleMessage",
    extends = PyMaybeInaccessibleMessage,
    model = INACCESSIBLE_MESSAGE_MODEL,
    kids = [(0, Kid::Obj(&CHAT_MODEL)),],
    consts = [(2, "0"),],
    sig = "(*, chat, message_id, date=0, **extras)",
    {
        #[getter]
        fn chat<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, 0, |m| Some(&m.chat), PyChat)
        }

        #[getter]
        fn message_id(&self) -> i64 {
            self.0.data().message_id
        }

        #[getter]
        fn date(&self) -> i64 {
            self.0.data().date
        }
    }
);

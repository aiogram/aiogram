//! `InaccessibleMessage` view, and the `MaybeInaccessibleMessage` union's dispatch.

use pyo3::prelude::*;

use super::{PyChat, PyMessage, view};
use crate::generated::types::{INACCESSIBLE_MESSAGE, InaccessibleMessage};
use crate::generated::unions::MaybeInaccessibleMessage;
use crate::views::cache::{View, Viewed};
use crate::views::convert;
use crate::views::node::Node;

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

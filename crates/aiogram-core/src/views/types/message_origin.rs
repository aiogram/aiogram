//! The four `MessageOrigin` variant views, and the union's dispatch.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::PyString;

use super::{PyChat, PyUser, view};
use crate::generated::types::{
    MESSAGE_ORIGIN_CHANNEL, MESSAGE_ORIGIN_CHAT, MESSAGE_ORIGIN_HIDDEN_USER, MESSAGE_ORIGIN_USER,
    MessageOriginChannel, MessageOriginChat, MessageOriginHiddenUser, MessageOriginUser,
};
use crate::generated::unions::MessageOrigin;
use crate::views::cache::{View, Viewed};
use crate::views::convert;
use crate::views::node::Node;

/// The view of a `MessageOrigin` member, from a parent view `parent`.
pub(crate) fn message_origin<'py, T: Viewed>(
    py: Python<'py>,
    parent: &View<T>,
    node: Node<MessageOrigin>,
) -> PyResult<Bound<'py, PyAny>> {
    use MessageOrigin as O;
    if let Some(origin) = node.child(|o| match o {
        O::User(v) => Some(v),
        _ => None,
    }) {
        return parent.wrap(py, origin, PyMessageOriginUser);
    }
    if let Some(origin) = node.child(|o| match o {
        O::HiddenUser(v) => Some(v),
        _ => None,
    }) {
        return parent.wrap(py, origin, PyMessageOriginHiddenUser);
    }
    if let Some(origin) = node.child(|o| match o {
        O::Chat(v) => Some(v),
        _ => None,
    }) {
        return parent.wrap(py, origin, PyMessageOriginChat);
    }
    if let Some(origin) = node.child(|o| match o {
        O::Channel(v) => Some(v),
        _ => None,
    }) {
        return parent.wrap(py, origin, PyMessageOriginChannel);
    }
    Err(convert::unknown_member("MessageOrigin"))
}

view!(
    PyMessageOriginUser(MessageOriginUser, MESSAGE_ORIGIN_USER, 1),
    "MessageOriginUser",
    {
        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            intern!(py, "user").clone()
        }

        #[getter]
        fn date<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.time(py, 1, |o| Some(o.date.0))
        }

        #[getter]
        fn sender_user<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, 2, |o| Some(&o.sender_user), PyUser)
        }
    }
);

view!(
    PyMessageOriginHiddenUser(MessageOriginHiddenUser, MESSAGE_ORIGIN_HIDDEN_USER, 1),
    "MessageOriginHiddenUser",
    {
        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            intern!(py, "hidden_user").clone()
        }

        #[getter]
        fn date<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.time(py, 1, |o| Some(o.date.0))
        }

        #[getter]
        fn sender_user_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 2, |o| Some(&o.sender_user_name))
        }
    }
);

view!(
    PyMessageOriginChat(MessageOriginChat, MESSAGE_ORIGIN_CHAT, 1),
    "MessageOriginChat",
    {
        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            intern!(py, "chat").clone()
        }

        #[getter]
        fn date<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.time(py, 1, |o| Some(o.date.0))
        }

        #[getter]
        fn sender_chat<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, 2, |o| Some(&o.sender_chat), PyChat)
        }

        #[getter]
        fn author_signature<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |o| o.author_signature.as_deref())
        }
    }
);

view!(
    PyMessageOriginChannel(MessageOriginChannel, MESSAGE_ORIGIN_CHANNEL, 1),
    "MessageOriginChannel",
    {
        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            intern!(py, "channel").clone()
        }

        #[getter]
        fn date<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.time(py, 1, |o| Some(o.date.0))
        }

        #[getter]
        fn chat<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, 2, |o| Some(&o.chat), PyChat)
        }

        #[getter]
        fn message_id(&self) -> i64 {
            self.0.data().message_id
        }

        #[getter]
        fn author_signature<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |o| o.author_signature.as_deref())
        }
    }
);

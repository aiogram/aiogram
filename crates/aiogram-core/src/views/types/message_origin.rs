//! The four `MessageOrigin` variant views, and the union's dispatch.

use super::chat::CHAT_MODEL;
use super::user::USER_MODEL;
use crate::views::model::{Kid, Parent, TelegramObject, UnionModel};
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

/// `MessageOrigin` as data (B-06): tagged by `type`, compared raw as the decoder does.
pub(crate) static MESSAGE_ORIGIN: UnionModel = UnionModel {
    name: "MessageOrigin",
    key: "type",
    arms: &[
        (br#""user""#, &MESSAGE_ORIGIN_USER_MODEL),
        (br#""hidden_user""#, &MESSAGE_ORIGIN_HIDDEN_USER_MODEL),
        (br#""chat""#, &MESSAGE_ORIGIN_CHAT_MODEL),
        (br#""channel""#, &MESSAGE_ORIGIN_CHANNEL_MODEL),
    ],
    other: None,
};

/// The `MessageOrigin` base (D83: the primary Bot API base is the real pyclass parent). Abstract: no
/// constructor and no model, so `from_json` / `register` on it raise `TypeError`.
#[pyclass(subclass, frozen, extends = TelegramObject, module = "aiogram.types", name = "MessageOrigin")]
pub(crate) struct PyMessageOrigin;

impl Parent for PyMessageOrigin {
    fn initializer() -> PyClassInitializer<Self> {
        TelegramObject::initializer().add_subclass(Self)
    }
}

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
    extends = PyMessageOrigin,
    model = MESSAGE_ORIGIN_USER_MODEL,
    kids = [(2, Kid::Obj(&USER_MODEL)),],
    consts = [(0, "\"user\""),],
    sig = "(*, type='user', date, sender_user, **extras)",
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
    extends = PyMessageOrigin,
    model = MESSAGE_ORIGIN_HIDDEN_USER_MODEL,
    kids = [],
    consts = [(0, "\"hidden_user\""),],
    sig = "(*, type='hidden_user', date, sender_user_name, **extras)",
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
    extends = PyMessageOrigin,
    model = MESSAGE_ORIGIN_CHAT_MODEL,
    kids = [(2, Kid::Obj(&CHAT_MODEL)),],
    consts = [(0, "\"chat\""),],
    sig = "(*, type='chat', date, sender_chat, author_signature=None, **extras)",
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
    extends = PyMessageOrigin,
    model = MESSAGE_ORIGIN_CHANNEL_MODEL,
    kids = [(2, Kid::Obj(&CHAT_MODEL)),],
    consts = [(0, "\"channel\""),],
    sig = "(*, type='channel', date, chat, message_id, author_signature=None, **extras)",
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

//! `Chat` view.

use pyo3::prelude::*;
use pyo3::types::PyString;

use super::view;
use crate::generated::enums::ChatType;
use crate::generated::types::{CHAT, Chat};
use crate::views::convert::{self, Strings};

static CHAT_TYPE: Strings = Strings::new();

/// `Chat.type` as `str`.
pub(crate) fn chat_type<'py>(py: Python<'py>, value: &ChatType) -> Bound<'py, PyString> {
    let unknown = match value {
        ChatType::Unknown(value) => Some(&**value),
        _ => None,
    };
    convert::wire_enum(py, &CHAT_TYPE, value, unknown)
}

view!(
    PyChat(Chat, CHAT, 1),
    "Chat",
    model = CHAT_MODEL,
    kids = [],
    consts = [],
    sig = "(*, id, type, title=None, username=None, first_name=None, last_name=None, is_forum=None, is_direct_messages=None, **extras)",
    {
        #[getter]
        fn id(&self) -> i64 {
            self.0.data().id
        }

        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            chat_type(py, &self.0.data().r#type)
        }

        #[getter]
        fn title<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 2, |c| c.title.as_deref())
        }

        #[getter]
        fn username<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |c| c.username.as_deref())
        }

        #[getter]
        fn first_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |c| c.first_name.as_deref())
        }

        #[getter]
        fn last_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 5, |c| c.last_name.as_deref())
        }

        #[getter]
        fn is_forum(&self) -> Option<bool> {
            self.0.data().is_forum
        }

        #[getter]
        fn is_direct_messages(&self) -> Option<bool> {
            self.0.data().is_direct_messages
        }
    }
);

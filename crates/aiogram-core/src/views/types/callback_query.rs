//! `CallbackQuery` view.

use super::inaccessible_message::MAYBE_INACCESSIBLE_MESSAGE;
use super::user::USER_MODEL;
use crate::views::model::Kid;
use pyo3::prelude::*;

use super::inaccessible_message::maybe_inaccessible;
use super::{PyUser, view};
use crate::generated::types::{CALLBACK_QUERY, CallbackQuery};

view!(
    PyCallbackQuery(CallbackQuery, CALLBACK_QUERY, 1),
    "CallbackQuery",
    model = CALLBACK_QUERY_MODEL,
    kids = [
        (1, Kid::Obj(&USER_MODEL)),
        (3, Kid::Union(&MAYBE_INACCESSIBLE_MESSAGE)),
    ],
    consts = [],
    sig = "(*, id, from_user, chat_instance, message=None, inline_message_id=None, data=None, game_short_name=None, **extras)",
    {
        #[getter]
        fn id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 0, |q| Some(&q.id))
        }

        #[getter]
        fn from_user<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, 1, |q| Some(&q.from_user), PyUser)
        }

        #[getter]
        fn chat_instance<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 2, |q| Some(&q.chat_instance))
        }

        #[getter]
        fn message<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            let view = &self.0;
            view.cached(py, 3, || {
                view.node
                    .child(|q| q.message.as_ref())
                    .map(|node| maybe_inaccessible(py, view, node))
                    .transpose()
            })
        }

        #[getter]
        fn inline_message_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |q| q.inline_message_id.as_deref())
        }

        #[getter]
        fn data<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 5, |q| q.data.as_deref())
        }

        #[getter]
        fn game_short_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 6, |q| q.game_short_name.as_deref())
        }
    }
);

//! `ReplyParameters` view (B-06): no decoded path reaches it, so it is built by its
//! constructor (and `SendMessage` in B-09).

use pyo3::prelude::*;
use pyo3::types::{PyInt, PyString};

use super::message_entity::MESSAGE_ENTITY_MODEL;
use super::{PyMessageEntity, view};
use crate::decode::ChatId;
use crate::generated::types::{REPLY_PARAMETERS, ReplyParameters};
use crate::views::convert;
use crate::views::model::Kid;

view!(
    PyReplyParameters(ReplyParameters, REPLY_PARAMETERS, 1),
    "ReplyParameters",
    model = REPLY_PARAMETERS_MODEL,
    kids = [(5, Kid::List(&Kid::Obj(&MESSAGE_ENTITY_MODEL))),],
    consts = [],
    bot_defaults = [(2, "allow_sending_without_reply"), (4, "parse_mode"),],
    sig = "(*, message_id=None, chat_id=None, allow_sending_without_reply=..., quote=None, quote_parse_mode=..., quote_entities=None, quote_position=None, checklist_task_id=None, poll_option_id=None, ephemeral_message_id=None, quote_rich_texts=None, **extras)",
    {
        #[getter]
        fn message_id(&self) -> Option<i64> {
            self.0.data().message_id
        }

        /// An `int` id or a `@username` `str`.
        #[getter]
        fn chat_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.cached(py, 1, || {
                Ok(self.0.data().chat_id.as_ref().map(|chat| match chat {
                    ChatId::Id(id) => PyInt::new(py, *id).into_any(),
                    ChatId::Username(name) => PyString::new(py, name).into_any(),
                }))
            })
        }

        #[getter]
        fn allow_sending_without_reply(&self) -> Option<bool> {
            self.0.data().allow_sending_without_reply
        }

        #[getter]
        fn quote<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |r| r.quote.as_deref())
        }

        #[getter]
        fn quote_parse_mode<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |r| r.quote_parse_mode.as_deref())
        }

        #[getter]
        fn quote_entities<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .tuple(py, 5, |r| r.quote_entities.as_deref(), PyMessageEntity)
        }

        #[getter]
        fn quote_position(&self) -> Option<i32> {
            self.0.data().quote_position
        }

        #[getter]
        fn checklist_task_id(&self) -> Option<i64> {
            self.0.data().checklist_task_id
        }

        #[getter]
        fn poll_option_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 8, |r| r.poll_option_id.as_deref())
        }

        #[getter]
        fn ephemeral_message_id(&self) -> Option<i64> {
            self.0.data().ephemeral_message_id
        }

        #[getter]
        fn quote_rich_texts(&self) -> PyResult<()> {
            Err(convert::opaque("ReplyParameters", "quote_rich_texts"))
        }
    }
);
